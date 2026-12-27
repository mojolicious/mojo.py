"""Request context."""

import asyncio
import contextlib
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Concatenate, cast
from urllib.parse import quote, urlencode

from mojolicious.logger import RequestLogger
from mojolicious.params import Params
from mojolicious.renderer import UNSET, RenderOptions
from mojolicious.sse import SSEEvent, build_event
from mojolicious.util import HTTPError, Markup, content_disposition, escape_path, maybe_await

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.plugins import helpers as _helpers
    from mojolicious.plugins import tags as _tags
    from mojolicious.request import ServerRequest
    from mojolicious.response import ServerResponse
    from mojolicious.router import Plan
    from mojolicious.user_agent import UserAgent
    from mojolicious.validator import Validation, ValidatorResult, Value
    from mojolicious.websocket import WebSocket

type ResponseHandler = Callable[['Context'], Any] | Mapping[str, Any]

if TYPE_CHECKING:
    type _FieldHelper = Callable[Concatenate[str, ...], Awaitable[Markup]]

    def _bound[**P, R](fn: Callable[Concatenate[Any, P], R]) -> Callable[P, R]:
        """Signature of a helper function without the context argument."""
        ...

    class _TimingHelpers:
        begin = staticmethod(_bound(_helpers.timing_begin))
        elapsed = staticmethod(_bound(_helpers.timing_elapsed))
        rps = staticmethod(_bound(_helpers.timing_rps))
        server_timing = staticmethod(_bound(_helpers.timing_server_timing))

    class _TagHelpers:
        asset = staticmethod(_bound(_tags.asset))
        button_to = staticmethod(_bound(_tags.button_to))
        check_box = staticmethod(_bound(_tags.check_box))
        csrf_field = staticmethod(_bound(_tags.csrf_field))
        favicon = staticmethod(_bound(_tags.favicon))
        file_field = staticmethod(_bound(_tags.file_field))
        form_for = staticmethod(_bound(_tags.form_for))
        hidden_field = staticmethod(_bound(_tags.hidden_field))
        image = staticmethod(_bound(_tags.image))
        input = staticmethod(_bound(_tags.input_))
        label_for = staticmethod(_bound(_tags.label_for))
        link_to = staticmethod(_bound(_tags.link_to))
        password_field = staticmethod(_bound(_tags.password_field))
        radio_button = staticmethod(_bound(_tags.radio_button))
        script = staticmethod(_bound(_tags.script))
        select_field = staticmethod(_bound(_tags.select_field))
        style = staticmethod(_bound(_tags.style))
        submit_button = staticmethod(_bound(_tags.submit_button))
        tag_with_error = staticmethod(_bound(_tags.tag_with_error))
        text_area = staticmethod(_bound(_tags.text_area))
        color_field: _FieldHelper
        date_field: _FieldHelper
        datetime_field: _FieldHelper
        email_field: _FieldHelper
        month_field: _FieldHelper
        number_field: _FieldHelper
        range_field: _FieldHelper
        search_field: _FieldHelper
        tel_field: _FieldHelper
        text_field: _FieldHelper
        time_field: _FieldHelper
        url_field: _FieldHelper
        week_field: _FieldHelper


class Content(dict[str, Markup]):
    """Partial content for layouts, missing sections are empty."""

    def __missing__(self, key: str) -> Markup:
        return Markup('')

    def __setitem__(self, key: str, value: str) -> None:
        super().__setitem__(key, Markup(value))


class Context:
    """Context for a single request, passed to every action, hook, and helper.

    Helpers registered with `app.helper()` become methods of the context.

    >>> async def action(ctx):
    ...     name = (await ctx.params()).get('name', 'World')
    ...     await ctx.render(text=f'Hello {name}!')
    """

    def __init__(self, app: 'App', req: 'ServerRequest', res: 'ServerResponse') -> None:
        self.app = app
        """Application that handles the request.

        >>> ctx.app.log.debug('Hello Mojo')
        """

        self.content = Content()
        """Partial content for layouts, the rendered view is available as `content.main`.

        .. code-block:: html+jinja

           <head>{{ content.head }}</head>
           <body>{{ content.main }}</body>
        """

        self.exception_format = app.exception_format
        """Format for exception and not found responses (`html`, `json`, or `txt`).

        Defaults to the value of `app.exception_format`.

        >>> ctx.exception_format = 'json'
        """

        self.log = RequestLogger(app.log, req.request_id)
        """Application logger that includes the request id with every message.

        >>> ctx.log.debug('This is a log message with request id')
        """

        self.plan: Plan | None = None
        """Routing results for the current request, or `None` if there is no matching route.

        >>> pattern = ctx.plan.endpoint.pattern.unparsed
        """

        self.req = req
        """HTTP request.

        >>> method = ctx.req.method
        >>> agent = ctx.req.get('User-Agent')
        >>> data = await ctx.req.json()
        """

        self.res = res
        """HTTP response.

        >>> ctx.res.set('Cache-Control', 'public, max-age=300')
        >>> ctx.res.append('Vary', 'Accept-Encoding')
        """

        self.stash: dict[str, Any] = dict(app.defaults)
        """Data storage for the current request, which includes the values of placeholders, and is available in views.

        >>> ctx.stash['title'] = 'Welcome!'
        >>> user_id = ctx.stash['id']
        """

        if req.max_message_size is None:
            req.max_message_size = app.max_request_size
        res.bind_context(self)

        self._finish_callbacks: list[Callable[[], Any]] = []
        self._helpers: dict[str, Any] = {}
        self._flash: Flash | None = None
        self._params: Params | None = None
        self._session: dict[str, Any] | None = None
        self._sse: asyncio.Queue[bytes | None] | None = None
        self._sse_closed = False
        self._validation: Validation | None = None
        self._ws: WebSocket | None = None

    if TYPE_CHECKING:
        # Default helpers are registered at runtime and can be replaced by plugins, replacements keep these signatures
        csrf_token = _helpers.csrf_token
        current_route = _helpers.current_route
        exception = _helpers.exception
        html_exception = _helpers.html_exception
        html_not_found = _helpers.html_not_found
        http_exception = _helpers.http_exception
        include = _helpers.include
        inspect = _helpers.inspect
        is_fresh = _helpers.is_fresh
        json_exception = _helpers.json_exception
        json_not_found = _helpers.json_not_found
        not_found = _helpers.not_found
        proxy_get = _helpers.proxy_get
        proxy_post = _helpers.proxy_post
        proxy_request = _helpers.proxy_request
        set_signed_cookie = _helpers.set_signed_cookie
        signed_cookie = _helpers.signed_cookie
        tag = _tags.tag
        txt_exception = _helpers.txt_exception
        txt_not_found = _helpers.txt_not_found
        websocket_exception = _helpers.websocket_exception
        tags: _TagHelpers
        timing: _TimingHelpers

        # Custom helpers are unknown to type checkers, so any attribute may exist
        def __getattr__(self, name: str) -> Any: ...

    async def accept(self, *, json: bool = False, protocols: list[str] | None = None) -> 'WebSocket':
        """Accept a WebSocket handshake, the returned connection can be used as an async iterator over messages.

        With `json` all messages are encoded and decoded automatically. The first of the `protocols` that has also been
        requested by the client is selected, and available as `ws.protocol`. Handshakes that have not been accepted when
        the action returns are denied.

        >>> @app.websocket('/echo')
        ... async def echo(ctx):
        ...     ws = await ctx.accept()
        ...     async for message in ws:
        ...         await ws.send(f'echo: {message}')
        """
        if self._ws is None:
            if (upgrade := self.res.upgrade) is None:
                raise RuntimeError('Request is not a WebSocket handshake')
            requested = [name.strip() for name in (self.req.get('Sec-WebSocket-Protocol') or '').split(',')]
            protocol = next((name for name in protocols or [] if name in requested), None)
            self._ws = await upgrade(json, protocol)
        return self._ws

    def accepts(self, allowed: list[str] | None = None) -> list[str] | None:
        """Select the best possible representations for the resource, or `None` if there are none.

        Based on the `Accept` header and extension.

        >>> if ctx.accepts(['json']):
        ...     await ctx.render(json={'hello': 'world'})
        >>> formats = ctx.accepts(['html', 'json'])
        """
        formats = self.app.mime.detect(self.req.get('Accept') or '')
        if isinstance(ext := self.stash.get('ext'), str):
            formats.insert(0, ext)
        if allowed is not None:
            formats = [fmt for fmt in formats if fmt in allowed]
        return formats or None

    @property
    def config(self) -> dict[str, Any]:
        """Application config.

        >>> name = ctx.config['name']
        """
        return self.app.config

    async def content_for(
        self, name: str, content: str | Callable[[], Any] | None = None, caller: Callable[[], Any] | None = None
    ) -> str:
        """Append partial content, can be used in templates with a `call` block.

        >>> await ctx.content_for('head', '<link rel="stylesheet" href="/app.css">')

        .. code-block:: html+jinja

           {% call content_for('head') %}<link rel="stylesheet" href="/app.css">{% endcall %}
        """
        if (source := caller if caller is not None else content) is not None:
            value = await maybe_await(source()) if callable(source) else source
            self.content[name] = self.content[name] + Markup(value)
        return ''

    def finish_sse(self) -> None:
        """Finish the Server-Sent Events response.

        >>> await ctx.write_sse('Goodbye World!')
        >>> ctx.finish_sse()
        """
        if self._sse is not None and not self._sse_closed:
            self._sse_closed = True
            self._sse.put_nowait(None)

    @property
    def flash(self) -> 'Flash':
        """Data storage persistent only for the next request, stored in the session.

        >>> ctx.flash['message'] = 'User created successfully!'
        >>> await ctx.redirect_to('show_user', id=23)
        """
        if self._flash is None:
            self._flash = Flash(self.session)
        return self._flash

    @property
    def home(self) -> Path:
        """Application home directory.

        >>> path = ctx.home / 'data' / 'important.txt'
        """
        return self.app.home

    @property
    def is_established(self) -> bool:
        """Check if a WebSocket connection has been established.

        >>> if ctx.is_established:
        ...     await ctx.ws.send('Hello!')
        """
        return self._ws is not None

    @property
    def is_session_active(self) -> bool:
        """Check if the session has been loaded.

        >>> user = ctx.session.get('user') if ctx.is_session_active else None
        """
        return self._session is not None

    @property
    def is_websocket(self) -> bool:
        """Check if the request is a WebSocket handshake.

        >>> if ctx.is_websocket:
        ...     ws = await ctx.accept()
        """
        return self.req.is_websocket

    @property
    def models(self) -> SimpleNamespace:
        """Application models.

        >>> user = await ctx.models.users.find(23)
        """
        return self.app.models

    def on_finish[F: Callable[[], Any]](self, fn: F) -> F:
        """Register a function to be called once the response has been sent or the client has disconnected.

        The function may be sync or async. Can also be used as a decorator.

        >>> ctx.on_finish(lambda: ctx.log.debug('Done'))
        >>> @ctx.on_finish
        ... async def cleanup():
        ...     await release_resources()
        """
        self._finish_callbacks.append(fn)
        return fn

    async def params(self, *, not_empty: bool = False) -> Params:
        """Get query and form parameters combined, with `not_empty` parameters without a value are ignored.

        >>> params = await ctx.params()
        >>> name = params.get('name', 'World')
        >>> names = params.get_all('name')

        For more control you can also access them separately.

        >>> page = ctx.req.query.get('page')
        >>> name = (await ctx.req.form()).get('name')
        """
        if self._params is None:
            params = Params(self.req.query)
            for name, value in await self.req.form():
                params.append(name, value)
            self._params = params
        return self._params.without_empty() if not_empty else self._params

    async def redirect_to(
        self,
        target: str,
        /,
        *,
        status: int = 302,
        fragment: str | None = None,
        query: Mapping[str, Any] | Params | None = None,
        **values: Any,
    ) -> None:
        """Send a redirect response, the location is generated with `url_for`.

        >>> await ctx.redirect_to('show_user', id=23)
        >>> await ctx.redirect_to('/index.html', status=301)
        >>> await ctx.redirect_to('https://mojolicious.org')
        """
        location = self.url_for(target, absolute=True, fragment=fragment, query=query, **values)
        await self.res.status(status).set('Location', location).send()

    async def render(
        self,
        *,
        text: str | None = None,
        json: Any = UNSET,
        yaml: Any = UNSET,
        data: bytes | None = None,
        inline: str | None = None,
        inline_layout: str | None = None,
        view: str | None = None,
        layout: str | None = None,
        format: str | None = None,
        variant: str | None = None,
        engine: str | None = None,
        status: int | None = None,
        pretty: bool = False,
        maybe: bool = False,
        **stash: Any,
    ) -> bool:
        """Render dynamic content and send it as response.

        Additional keyword arguments are added to the stash. With `maybe` the return value is `False` if nothing could
        be rendered, instead of raising `LookupError`.

        >>> await ctx.render(text='Hello World!')
        >>> await ctx.render(json={'hello': 'world'}, status=201)
        >>> await ctx.render(data=image, format='png')
        >>> await ctx.render(inline='{{ 1 + 1 }}')
        >>> await ctx.render(view='users/list', users=users)
        >>> await ctx.render(view='users/feed', format='xml')
        """
        options = RenderOptions(
            text=text, json=json, yaml=yaml, data=data, inline=inline, inline_layout=inline_layout, view=view,
            layout=layout, format=format, variant=variant, engine=engine, status=status, pretty=pretty,
        )  # fmt: skip
        self.stash.update(stash)
        app = self.app
        await app.hooks.run_hook('render:before', self, options)

        if (result := await app.renderer.render(self, options)) is None:
            if maybe:
                return False
            raise LookupError('Nothing could be rendered')
        return await app.renderer.respond(self, result, options.status)

    async def render_to_string(
        self,
        view: str | None = None,
        /,
        *,
        text: str | None = None,
        json: Any = UNSET,
        yaml: Any = UNSET,
        data: bytes | None = None,
        inline: str | None = None,
        inline_layout: str | None = None,
        layout: str | None = None,
        format: str | None = None,
        variant: str | None = None,
        engine: str | None = None,
        pretty: bool = False,
        **stash: Any,
    ) -> Markup | None:
        """Render content to a string instead of sending a response.

        Additional stash values are only visible during rendering. The return value is `None` if nothing could be
        rendered.

        >>> html = await ctx.render_to_string('mails/welcome', user='sri')
        >>> two = await ctx.render_to_string(inline='{{ 1 + 1 }}')
        """
        options = RenderOptions(
            text=text, json=json, yaml=yaml, data=data, inline=inline, inline_layout=inline_layout, view=view,
            layout=layout, format=format, variant=variant, engine=engine, pretty=pretty,
        )  # fmt: skip
        missing = object()
        previous = {name: self.stash.get(name, missing) for name in stash}
        self.stash.update(stash)
        try:
            result = await self.app.renderer.render(self, options)
        finally:
            for name, value in previous.items():
                if value is missing:
                    del self.stash[name]
                else:
                    self.stash[name] = value
        return None if result is None else Markup(result.output.decode())

    async def respond_to(self, **handlers: ResponseHandler) -> None:
        """Automatically select the best possible representation for the resource.

        Handlers are functions or arguments for `render`. Without a match the `any` representation or an empty `204`
        response is used.

        >>> await ctx.respond_to(
        ...     json={'json': {'message': 'Welcome!'}},
        ...     html={'view': 'welcome'},
        ...     any=lambda ctx: ctx.redirect_to('index'),
        ... )
        """
        handler = next((handlers[fmt] for fmt in self.accepts() or [] if fmt in handlers), handlers.get('any'))
        if callable(handler):
            await maybe_await(handler(self))
        elif handler is not None:
            await self.render(**handler)
        if not self.res.is_sent:
            await self.res.status(204).send()

    def schema(self, schema: Mapping[str, Any] | str) -> Callable[[Any], 'ValidatorResult']:
        """Get a validation function for a named or inline JSON schema.

        >>> validate = ctx.schema({'type': 'object', 'required': ['name']})
        >>> result = validate({'name': 'sri'})
        >>> result.is_valid
        True
        """
        return self.app.validator.schema(schema)

    async def send_file(
        self, path: str | Path, /, *, directory: str | Path | None = None, download: str | None = None
    ) -> None:
        """Send a file, with support for range requests and conditional GET.

        With `directory` the path is relative to that directory and is not allowed to leave it, which makes it safe
        to use with paths from user input, files that do not exist result in a `404`. With `download` the file is sent
        as an attachment, so browsers save it with that name.

        >>> await ctx.send_file(ctx.home / 'reports' / 'latest.pdf', download='report.pdf')
        >>> await ctx.send_file(ctx.stash['name'], directory=ctx.home / 'uploads')
        """
        file = Path(path)
        if directory is not None:
            base = Path(directory).resolve()
            try:
                file = (base / file).resolve()
                found = file.is_relative_to(base) and file.is_file()
            # Invalid paths, like with NUL characters
            except ValueError:
                found = False
            if not found:
                raise HTTPError(404)
        if download is not None:
            self.res.set('Content-Disposition', content_disposition(download))
        await self.app.static.serve_file(self, file)

    @property
    def session(self) -> dict[str, Any]:
        """Persistent data storage for the next few requests, stored in a signed cookie.

        Cookies are usually limited to 4KiB by browsers.

        >>> ctx.session['user'] = 'sri'
        >>> user = ctx.session.get('user')
        >>> del ctx.session['user']

        The lifetime can be changed for a single session, in seconds from now or with an absolute epoch time.

        >>> ctx.session['expiration'] = 604800
        >>> ctx.session['expires'] = 1  # Delete the session
        """
        if self._session is None:
            self._session = self.app.session.load(self) or {}
        return self._session

    @property
    def ua(self) -> 'UserAgent':
        """Application user agent.

        >>> res = await ctx.ua.get('https://mojolicious.org')
        >>> title = (await res.html()).at('title').text()
        """
        return self.app.ua

    def url_for(
        self,
        target: str | None = None,
        /,
        *,
        absolute: bool = False,
        fragment: str | None = None,
        query: Mapping[str, Any] | Params | None = None,
        **values: Any,
    ) -> str:
        """Generate a URL for a route name, a path, or the current route.

        Additional keyword arguments are values for placeholders.

        >>> ctx.url_for('show_user', id=23)
        >>> ctx.url_for('/some/path', absolute=True, fragment='whatever')
        >>> ctx.url_for('current', query={'foo': 'bar'})
        """
        if target is None or target == 'current':
            if self.plan is None:
                raise LookupError('No current route to generate URL for')
            path, websocket = self.plan.render(values)
            return self._url_for_path(path, websocket, absolute, fragment, query)
        if _is_absolute(target):
            return target
        if target.startswith('/'):
            return self._url_for_path(_escape_target(target), False, absolute, fragment, query)

        if (route := self.app.router.lookup(target)) is None:
            raise LookupError(f'No route "{target}" to generate URL for')
        return self._url_for_path(route.render(values), route.has_websocket(), absolute, fragment, query)

    def url_for_asset(self, path: str, *, absolute: bool = False) -> str:
        """Generate a URL for a static asset with a checksum in its name.

        >>> url = ctx.url_for_asset('/app.js')
        """
        if _is_absolute(path):
            return path
        return self.url_for(self.app.static.asset_path(path), absolute=absolute)

    def url_for_file(self, path: str, *, absolute: bool = False) -> str:
        """Generate a URL for a static file.

        >>> ctx.url_for_file('/logo.png')
        '/static/logo.png'
        >>> ctx.url_for_file('/logo.png', absolute=True)
        'http://example.com/static/logo.png'
        """
        if _is_absolute(path):
            return path
        return self.url_for(self.app.static.file_path(path), absolute=absolute)

    def url_with(
        self,
        target: str | None = None,
        /,
        *,
        absolute: bool = False,
        fragment: str | None = None,
        query: Mapping[str, Any] | None = None,
        **values: Any,
    ) -> str:
        """Generate a URL like `url_for` and preserve the current query parameters, use `None` to remove one.

        >>> ctx = app.new_mock_context(path='/list?q=mojo&page=1')
        >>> ctx.url_with('/list', query={'page': 2})
        '/list?q=mojo&page=2'
        >>> ctx.url_with('/list', query={'page': None})
        '/list?q=mojo'
        """
        # Params, so repeated values like "?tag=a&tag=b" are kept
        params = Params(self.req.query)
        for name, value in (query or {}).items():
            params.remove(name)
            if value is None:
                continue
            items: list[Any] = list(cast(list[Any], value)) if isinstance(value, list | tuple) else [value]
            for item in items:
                params.append(name, str(item))
        return self.url_for(target, absolute=absolute, fragment=fragment, query=params, **values)

    async def validation(self) -> 'Validation':
        """Validate form and query parameters.

        For CSRF protection the token can also be sent with an `X-CSRF-Token` header.

        >>> v = await ctx.validation()
        >>> v.required('title', 'trim').size(3, 50)
        >>> title = v.get('title')
        >>> v.required('tarball').upload().size(1, 1048576)
        >>> tarball = v.get('tarball')
        """
        if self._validation is None:
            params = await self.params()
            data: dict[str, list[Value]] = {}
            for name, value in params:
                data.setdefault(name, []).append(value)
            async for upload in self.req.files():
                data.setdefault(upload.name, []).append(upload)
            csrf_token = self.session.get('csrf_token')
            # Ajax requests can send the token in a header instead
            if csrf_token is not None and 'csrf_token' not in data and (header := self.req.get('X-CSRF-Token')):
                data['csrf_token'] = [header]
            self._validation = self.app.validator.validation(data, csrf_token)
        return self._validation

    async def write_sse(
        self, text: str | None = None, /, *, type: str = 'message', id: str | None = None, comment: str | None = None
    ) -> None:
        """Write a Server-Sent Event, calling this method without text or comment just sends the response headers.

        Waits until the event has been sent, so slow clients cannot make unsent events pile up in memory.

        >>> await ctx.write_sse('Hello World!')
        >>> await ctx.write_sse('Hello again!', type='greeting', id='23')
        >>> await ctx.write_sse(comment='Keep the connection alive')
        """
        if self._sse is None:
            queue = self._sse = asyncio.Queue[bytes | None]()
            self.on_finish(self._close_sse)
            await self.res.type('text/event-stream').set('Cache-Control', 'no-cache').send(_drain(queue))
        if (text is not None or comment is not None) and not self._sse_closed:
            self._sse.put_nowait(build_event(SSEEvent(text=text or '', type=type, id=id, comment=comment)))
            await self._sse.join()

    @property
    def ws(self) -> 'WebSocket | None':
        """Established WebSocket connection, or `None` if the handshake has not been accepted yet.

        >>> await ctx.accept()
        >>> await ctx.ws.send('Hello World!')
        """
        return self._ws

    async def _finished(self) -> None:
        for fn in list(self._finish_callbacks):
            # One failing callback must not keep the others from releasing their resources
            try:
                await maybe_await(fn())
            except Exception:
                self.log.exception('Exception in finish callback')

    def _close_sse(self) -> None:
        self.finish_sse()
        # The response is over, release all writers, even if the event they wait for will never be sent
        if (queue := self._sse) is not None:
            with contextlib.suppress(ValueError):
                while True:
                    queue.task_done()

    def _url_for_path(
        self,
        path: str,
        websocket: bool,
        absolute: bool,
        fragment: str | None,
        query: Mapping[str, Any] | Params | None,
    ) -> str:
        path = escape_path(self.req.base_path, slash=True) + (path or '/')
        if query:
            path += '?' + (str(query) if isinstance(query, Params) else urlencode(query, doseq=True))
        if fragment is not None:
            path += '#' + quote(fragment)
        if not absolute and not websocket:
            # Browsers would mistake a path like "//example.com" for another host
            return '/.' + path if _HOST_PATH_RE.match(path) is not None else path
        url = self.req.base_url + path
        return 'ws' + url.removeprefix('http') if websocket else url


class Flash:
    """Flash values, reading returns values from the previous request and writing stores them for the next one.

    >>> ctx.flash['message'] = 'User created successfully!'
    >>> if 'message' in ctx.flash:
    ...     message = ctx.flash['message']
    """

    def __init__(self, session: dict[str, Any]) -> None:
        self._session = session

    def __contains__(self, name: str) -> bool:
        return name in self._session.get('flash', {})

    def __getitem__(self, name: str) -> Any:
        return self._session.get('flash', {})[name]

    def __setitem__(self, name: str, value: Any) -> None:
        self._session.setdefault('next_flash', {})[name] = value

    def get(self, name: str, default: Any = None) -> Any:
        """Get a flash value from the previous request.

        >>> message = ctx.flash.get('message', 'Nothing to report')
        """
        return self._session.get('flash', {}).get(name, default)


async def _drain(queue: asyncio.Queue[bytes | None]) -> AsyncIterator[bytes]:
    while (chunk := await queue.get()) is not None:
        yield chunk
        # Resumed only after the server has sent the chunk
        queue.task_done()
    queue.task_done()


def _escape_target(target: str) -> str:
    # Like Perl's Mojo::Path, characters that are already escaped stay as they are, and so do a query and fragment
    return quote(target, safe="/!$&'()*+,;=:@%?#")


# URLs with a scheme (like "mailto:"), protocol relative URLs and fragments are used as they are (like Perl)
_ABSOLUTE_RE = re.compile(r'(?:[^:/?#]+:|//|#)')
# Browsers ignore tabs and line breaks, and treat backslashes like slashes
_HOST_PATH_RE = re.compile(r'/[\t\r\n]*[/\\]')


def _is_absolute(url: str) -> bool:
    return _ABSOLUTE_RE.match(url) is not None
