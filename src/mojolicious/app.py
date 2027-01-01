"""Application."""

import logging
import os
import re
import sys
from collections.abc import Callable
from functools import partial, wraps
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Concatenate, overload

from mojolicious.cli import CLI
from mojolicious.context import Context
from mojolicious.headers import Headers
from mojolicious.hooks import APP_HOOKS, AppHook, Hook, Hooks
from mojolicious.logger import LogHistory, default_level
from mojolicious.mime import Mime
from mojolicious.plugins.mount import Mount
from mojolicious.renderer import Renderer
from mojolicious.request import ServerRequest
from mojolicious.response import ResponseBody, ServerResponse
from mojolicious.router import PlaceholderType, Route, Router
from mojolicious.router.route import RouteArg
from mojolicious.session import Session
from mojolicious.static import Static
from mojolicious.util import HTTPError
from mojolicious.validator import Validator

if TYPE_CHECKING:
    from mojolicious.asgi import ASGIApp, Receive, Scope, Send
    from mojolicious.user_agent import UserAgent
    from mojolicious.user_agent.test import TestUserAgent

type Helper = Callable[..., Any]

_DOT_SEGMENTS_RE = re.compile(r'(?:^|/)\.\.?(?:/|$)')


class App:
    """Web application, it is also an ASGI application that can be used with any ASGI server.

    >>> from mojolicious import App
    >>> app = App()
    >>>
    >>> @app.get('/')
    ... async def index(ctx):
    ...     await ctx.render(text='Hello World!')
    >>>
    >>> app.start()
    """

    def __init__(
        self,
        *,
        config: dict[str, Any] | None = None,
        detect_import: bool = True,
        exception_format: str = 'html',
        home: str | Path | None = None,
        mode: str | None = None,
        secrets: list[str] | None = None,
    ) -> None:
        caller = sys._getframe(1)  # pyright: ignore[reportPrivateUsage]
        caller_file = Path(caller.f_code.co_filename).resolve()

        self.config: dict[str, Any] = config if config is not None else {}
        """Application config.

        >>> app.config['name'] = 'My Application'
        >>> app.config.update(foo='test', bar=23)
        """

        self.defaults: dict[str, Any] = {}
        """Default values for `ctx.stash`, copied for every new request.

        >>> app.defaults['title'] = 'Welcome!'
        """

        self.detect_import = detect_import
        """Detect if the application has been imported by another module, enabled by default.

        The command line interface is not started for imported applications.

        >>> app.detect_import = False
        """

        self.exception_format = exception_format
        """Format for exception and not found responses (`html`, `json`, or `txt`), defaults to `html`.

        >>> app.exception_format = 'json'
        """

        self.home = Path(home) if home is not None else caller_file.parent
        """Home directory of the application, defaults to the directory of the file that created it.

        >>> path = app.home / 'data' / 'important.txt'
        """

        self.hooks = Hooks(APP_HOOKS)
        """Registered hooks, see `hook()` for how to add one.

        >>> app.hooks.remove_hook('dispatch:before')
        """

        self.cli = CLI(self)
        """Command line interface.

        >>> app.cli.command_paths.append(app.home / 'more_commands')
        """

        self.max_request_size = 16 * 1024 * 1024
        """Maximum size of request bodies in bytes, defaults to 16MiB.

        Larger ones result in a `413` response. The limit can also be changed for a single request with
        `ctx.req.max_message_size`.

        >>> app.max_request_size = 1024**3
        """

        self.mime = Mime()
        """MIME types.

        >>> app.mime.custom['twt'] = 'text/tweet'
        """

        self.mode = mode or os.environ.get('MOJO_MODE') or 'development'
        """Operating mode, defaults to the value of the `MOJO_MODE` environment variable or `development`.

        >>> database = 'myapp_dev' if app.mode == 'development' else 'myapp'
        """

        self.models = SimpleNamespace()
        """Storage for user-defined models, also available as `ctx.models`.

        >>> app.models.users = Users()
        """

        self.moniker = caller_file.stem
        """Name of the application, defaults to the name of the file that created it, used for the logger.

        >>> database = app.home / f'{app.moniker}.db'
        """

        self.mounts: list[Mount] = []
        """Applications mounted with the `mount` plugin.

        >>> paths = [mounted.prefix for mounted in app.mounts]
        """

        self.renderer = Renderer()
        """Renderer for dynamic content.

        >>> app.renderer.auto_compress = False
        >>> app.renderer.view_paths.insert(0, app.home / 'themes' / 'blue' / 'views')
        """

        self.router = Router()
        """Router, routes are considered final once the application has started handling requests.

        >>> r = app.router
        >>> r.get('/foo/bar').to('test#foo', title='Hello Mojo!')
        >>> r.post('/baz').to('test#baz')
        """

        self.secrets = secrets if secrets is not None else ['Insecure']
        """Secret passphrases used for signed cookies and the like.

        The insecure default value should always be changed. Only the first one is used to sign new values, but all of
        them to verify existing ones, so passphrases can be rotated by adding new ones to the front.

        >>> app.secrets = ['new_passw0rd', 'old_passw0rd', 'very_old_passw0rd']
        """

        self.session = Session(self)
        """Session manager, see `ctx.session` for how to work with session data.

        >>> app.session.cookie_name = 'mysession'
        """

        self.static = Static()
        """Static file server.

        >>> app.static.public_paths.append(app.home / 'more_files')
        """

        self.validator = Validator()
        """Validator for JSON schemas and forms.

        >>> app.validator.add_filter('lower', lambda value: value.lower())
        """

        self.log = logging.getLogger(f'mojolicious.app.{self.moniker}')
        """Application logger from the `logging` module.

        The level defaults to the value of the `MOJO_LOG_LEVEL` environment variable, or `trace` in development mode and
        `info` otherwise.

        >>> app.log.debug('It works')
        """

        self.log.setLevel(default_level(self.mode))
        # Applications with the same moniker share a logger
        if self.mode == 'development' and not any(isinstance(handler, LogHistory) for handler in self.log.handlers):
            self.log.addHandler(LogHistory())

        self.renderer.view_paths.insert(0, self.home / 'views')
        self.static.public_paths.insert(0, self.home / 'public')
        self.router.namespaces.append('controllers')

        self._context_class: type[Context] = type('Context', (Context,), {})
        self._helpers: list[str] = []
        self._is_warm = False
        self._middleware: list[tuple[Callable[..., ASGIApp], tuple[Any, ...], dict[str, Any]]] = []
        self._asgi: ASGIApp | None = None
        self._ua: UserAgent | None = None

        from mojolicious.plugins.conditions import conditions_plugin
        from mojolicious.plugins.helpers import helpers_plugin
        from mojolicious.plugins.jinja import jinja_plugin
        from mojolicious.plugins.tags import tags_plugin

        self.plugin(helpers_plugin)
        self.plugin(tags_plugin)
        self.plugin(conditions_plugin)
        self.plugin(jinja_plugin)

    async def __call__(self, scope: 'Scope', receive: 'Receive', send: 'Send') -> None:
        """ASGI entry point, handles a single connection.

        .. code-block:: text

           $ uvicorn myapp:app
        """
        if (asgi := self._asgi) is None:
            from mojolicious.asgi import handle, reverse_proxy

            asgi = partial(handle, self)
            # The first middleware is the outermost, so it sees requests first, like with Plack::Builder in Perl
            for middleware, args, options in reversed(self._middleware):
                asgi = middleware(asgi, *args, **options)
            if os.environ.get('MOJO_REVERSE_PROXY', '') not in ('', '0'):
                asgi = partial(reverse_proxy, asgi)
            self._asgi = asgi
        await asgi(scope, receive, send)

    def any(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching the listed request methods, or all methods if there are none.

        >>> @app.any(['GET', 'POST'], '/form')
        ... async def form(ctx): ...
        """
        return self.router.any(*args, **constraints)

    @property
    def helpers(self) -> list[str]:
        """Names of all registered helpers, nested helpers are listed by their namespace.

        >>> 'current_route' in app.helpers
        True
        """
        return list(self._helpers)

    def decorate_context(self, name: str, value: Any) -> None:
        """Add a method or property to the context class of this application.

        Names that are already used by the context raise `AttributeError`.

        >>> app.decorate_context('user_agent', property(lambda ctx: ctx.req.get('User-Agent')))
        >>> app.decorate_context('hello', lambda ctx, name: f'Hello {name}!')
        """
        if hasattr(Context, name):
            raise AttributeError(f'The name "{name}" is already used by the context')
        setattr(self._context_class, name, value)

    def delete(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only `DELETE` requests.

        >>> @app.delete('/user/:id')
        ... async def remove_user(ctx): ...
        """
        return self.router.delete(*args, **constraints)

    def get(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only `GET` requests.

        >>> @app.get('/user/:id')
        ... async def show_user(ctx):
        ...     await ctx.render(text=f'User {ctx.stash["id"]}')
        """
        return self.router.get(*args, **constraints)

    async def handle_request(self, ctx: Context) -> None:
        """Handle a new request, used by the ASGI adapter.

        >>> await app.handle_request(ctx)
        """
        # Could be used to bypass access checks
        if _DOT_SEGMENTS_RE.search(ctx.req.path) is not None:
            raise HTTPError(400, 'Invalid path')
        if await self.hooks.run_hook('dispatch:before', ctx) is True:
            return
        if not ctx.is_websocket and await self.static.dispatch(ctx):
            return
        if await self.hooks.run_hook('router:before', ctx) is True:
            return
        if await self.router.dispatch(ctx):
            # Automatically render the "controller/action" view if the action did not send a response itself
            if not ctx.res.is_sent and not ctx.is_websocket and not await ctx.render(maybe=True):
                await ctx.not_found()
        elif not ctx.is_websocket:
            await ctx.not_found()

    @overload
    def helper(self, target: str, /) -> Callable[[Helper], Helper]: ...

    @overload
    def helper[H: Helper](self, target: H, /) -> H: ...

    def helper(self, target: str | Helper, /) -> Any:
        """Register a helper with a decorator, it will be available as a context method named after the function.

        A name can be passed for different names, and names with a dot, like `reply.text`, create nested helpers
        (`ctx.reply.text()`).

        >>> @app.helper
        ... def greeting(ctx, name):
        ...     return f'Hello {name}!'
        >>>
        >>> @app.helper('reply.shout')
        ... async def shout(ctx, text):
        ...     await ctx.render(text=text.upper())
        """
        if callable(target):
            return self.helper(target.__name__)(target)
        name = target

        def decorator(fn: Helper) -> Helper:
            namespace, _, method = name.rpartition('.')
            if '.' in namespace:
                raise ValueError(f'The name "{name}" exceeds the maximum depth (2) for nested helpers')
            if not namespace:
                self.decorate_context(name, _helper_method(fn))
                self._helpers.append(name)
                return fn

            if not isinstance(helpers := getattr(self._context_class, namespace, None), _NestedHelpers):
                helpers = _NestedHelpers(namespace)
                self.decorate_context(namespace, helpers)
                self._helpers.append(namespace)
            helpers.add(method, fn)
            return fn

        return decorator

    def hook(self, name: AppHook) -> Callable[[Hook], Hook]:
        """Register a hook with a decorator.

        >>> @app.hook('dispatch:before')
        ... async def before(ctx):
        ...     ctx.res.set('Server', 'Mojo')
        """

        def decorator(fn: Hook) -> Hook:
            self.hooks.add_hook(name, fn)
            return fn

        return decorator

    def middleware[**P](
        self, middleware: Callable[Concatenate[Any, P], 'ASGIApp'], /, *args: P.args, **options: P.kwargs
    ) -> None:
        """Wrap the application with ASGI middleware, which gets the application and options.

        It works with all commands, tests, and ASGI servers. The first middleware added is the outermost.

        >>> from starlette.middleware.cors import CORSMiddleware
        >>> app.middleware(CORSMiddleware, allow_origins=['https://example.com'])
        """
        self._middleware.append((middleware, args, options))
        self._asgi = None

    def new_context(self, req: ServerRequest, res: ServerResponse) -> Context:
        """Create a context for this application.

        >>> ctx = app.new_context(req, res)
        """
        if not self._is_warm:
            self.warmup()
        return self._context_class(self, req, res)

    def new_mock_context(
        self, *, method: str = 'GET', path: str = '/', headers: list[tuple[str, str]] | None = None
    ) -> Context:
        """Create a mock context, useful for testing helpers.

        >>> ctx = app.new_mock_context(path='/foo?bar=baz', headers=[('Accept', 'text/html')])
        >>> ctx.req.query['bar']
        'baz'
        >>> ctx.url_for('/test')
        '/test'
        """

        async def sender(res: ServerResponse, body: ResponseBody) -> None:
            pass

        path, _, query_string = path.partition('?')
        req = ServerRequest(method=method, path=path, query_string=query_string, headers=Headers(headers or []))
        return self.new_context(req, ServerResponse(sender))

    def on_start(self, fn: Hook) -> Hook:
        """Register a function for the `app:start` hook, which runs during application startup.

        >>> @app.on_start
        ... async def connect(app):
        ...     app.models.db = await connect_database()
        """
        self.hooks.add_hook('app:start', fn)
        return fn

    def on_stop(self, fn: Hook) -> Hook:
        """Register a function for the `app:stop` hook, which runs during application shutdown.

        >>> @app.on_stop
        ... async def disconnect(app):
        ...     await app.models.db.close()
        """
        self.hooks.add_hook('app:stop', fn)
        return fn

    def options(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only `OPTIONS` requests.

        >>> @app.options('/user/:id')
        ... async def user_options(ctx): ...
        """
        return self.router.options(*args, **constraints)

    def patch(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only `PATCH` requests.

        >>> @app.patch('/user/:id')
        ... async def update_user(ctx): ...
        """
        return self.router.patch(*args, **constraints)

    def plugin[**P, T](self, plugin: Callable[Concatenate['App', P], T], /, *args: P.args, **options: P.kwargs) -> T:
        """Register a plugin, which is a function that gets the application and options, and return its result.

        >>> app.plugin(toml_config)
        >>> app.plugin(mount, app=blog, path='/blog')
        """
        return plugin(self, *args, **options)

    def post(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only `POST` requests.

        >>> @app.post('/user')
        ... async def create_user(ctx): ...
        """
        return self.router.post(*args, **constraints)

    def put(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only `PUT` requests.

        >>> @app.put('/user/:id')
        ... async def replace_user(ctx): ...
        """
        return self.router.put(*args, **constraints)

    def query(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only `QUERY` requests.

        >>> @app.query('/users')
        ... async def search_users(ctx): ...
        """
        return self.router.query(*args, **constraints)

    def start(self, *args: str) -> None:
        """Start the command line interface, arguments are taken from `sys.argv` by default.

        Does nothing if the application has been imported by another module, unless `detect_import` is disabled.

        >>> app.start()
        >>> app.start('server', '-l', 'http://*:8080')
        """
        caller = sys._getframe(1).f_globals.get('__name__')  # pyright: ignore[reportPrivateUsage]
        if self.detect_import and caller != '__main__':
            return
        self.cli.run(list(args) or None)

    def test_ua(self) -> 'TestUserAgent':
        """Create a test user agent for this application.

        >>> with app.test_ua() as t:
        ...     t.get_ok('/').status_is(200).text_like('h1', r'Hello')
        """
        from mojolicious.user_agent.test import TestUserAgent

        return TestUserAgent(self)

    @property
    def ua(self) -> 'UserAgent':
        """HTTP and WebSocket user agent.

        >>> res = await app.ua.get('https://mojolicious.org')
        >>> title = (await res.html()).at('title').text()
        """
        if self._ua is None:
            from mojolicious.user_agent import UserAgent

            self._ua = UserAgent()
            # Registered late, so other "app:stop" hooks can still use the user agent
            self.hooks.add_hook('app:stop', self._close_ua)
        return self._ua

    async def _close_ua(self, app: 'App') -> None:
        ua, self._ua = self._ua, None
        if ua is not None:
            await ua.aclose()

    def under(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route with an intermediate destination, returning `False` from its action stops dispatch.

        >>> admin = app.under('/admin').to(authenticate)

        >>> admin = app.under('/admin').to(authenticate)
        >>> admin.get('/dashboard').to('admin#dashboard')
        """
        return self.router.under(*args, **constraints)

    def warmup(self) -> None:
        """Warm up caches, usually called automatically.

        >>> app.warmup()
        """
        self._is_warm = True
        if self.secrets == ['Insecure']:
            self.log.warning('Your secret passphrase needs to be changed (see FAQ for more)')
        self.renderer.warmup()
        self.static.warmup()

    def websocket(self, *args: RouteArg, **constraints: PlaceholderType) -> Route:
        """Generate a route matching only WebSocket handshakes.

        >>> @app.websocket('/echo')
        ... async def echo(ctx):
        ...     async for message in await ctx.accept():
        ...         await ctx.ws.send(f'echo: {message}')
        """
        return self.router.websocket(*args, **constraints)


class _NestedHelpers:
    """Descriptor that gives every context its own namespace of nested helpers.

    The methods are shared by all contexts and only bound once (like mojo.js).
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self.namespace: type[Any] = type(name, (), {'__slots__': ('_ctx',)})

    def __get__(self, ctx: Context | None, owner: type) -> Any:
        if ctx is None:
            return self
        namespace = self.namespace()
        namespace._ctx = ctx
        setattr(ctx, self.name, namespace)
        return namespace

    def add(self, name: str, fn: Helper) -> None:
        @wraps(fn)
        def method(namespace: Any, *args: Any, **kwargs: Any) -> Any:
            return fn(namespace._ctx, *args, **kwargs)

        setattr(self.namespace, name, method)


def _helper_method(fn: Helper) -> Helper:
    @wraps(fn)
    def method(ctx: Context, *args: Any, **kwargs: Any) -> Any:
        return fn(ctx, *args, **kwargs)

    return method
