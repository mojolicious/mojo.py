"""Default helpers."""

import linecache
import os
import platform
import pprint
import re
import secrets
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Unpack

from mojolicious.logger import LogHistory
from mojolicious.plugins.jinja import JINJA_PATH
from mojolicious.session import sign, verify
from mojolicious.util import HTTPError, Markup, maybe_await, status_message
from mojolicious.validator import mask_csrf_token
from mojolicious.version import __version__

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context
    from mojolicious.response import CookieOptions
    from mojolicious.router import Route
    from mojolicious.user_agent import RequestKwargs

_PLACEHOLDER_RE = re.compile(r'(<[^>]+>|[:#*]\w+)')


@dataclass(slots=True)
class ExceptionInfo:
    """Information about an exception for the debug page."""

    message: str
    frames: list[traceback.FrameSummary]
    line: int | None
    context: list[tuple[int, str]]
    is_template: bool = False

    @classmethod
    def from_exception(cls, error: BaseException, lines: int = 5) -> 'ExceptionInfo':
        message = ''.join(traceback.format_exception_only(error)).strip()
        stack = traceback.extract_tb(error.__traceback__)
        frames = list(reversed(stack))
        # Show the template if the exception was raised by Jinja
        frame = next((frame for frame in frames if not frame.filename.startswith(JINJA_PATH)), None)
        if frame is None or (number := frame.lineno) is None:
            return cls(message, frames, None, [])
        source: str | None = getattr(error, 'template_source', None)
        is_inline = source is not None and frame.filename in ('<template>', '<unknown>')
        code = source.splitlines() if source is not None and is_inline else linecache.getlines(frame.filename)
        start = max(number - lines, 1)
        context = [(num, line.rstrip('\n')) for num, line in enumerate(code[start - 1 : number + lines], start)]
        return cls(message, frames, number, context, is_inline or frame.filename.endswith('.jinja'))


@dataclass(slots=True)
class RouteRow:
    """Route information for the debug page."""

    # Text and placeholders take turns
    parts: list[str]
    path: str
    depth: int
    methods: str
    name: str | None
    custom_name: bool
    regex: str


def helpers_plugin(app: 'App') -> None:
    """Register the default helpers."""
    for name, fn in [
        ('csrf_token', csrf_token),
        ('current_route', current_route),
        ('exception', exception),
        ('html_exception', html_exception),
        ('html_not_found', html_not_found),
        ('http_exception', http_exception),
        ('include', include),
        ('inspect', inspect),
        ('is_fresh', is_fresh),
        ('json_exception', json_exception),
        ('json_not_found', json_not_found),
        ('not_found', not_found),
        ('proxy_get', proxy_get),
        ('set_signed_cookie', set_signed_cookie),
        ('signed_cookie', signed_cookie),
        ('proxy_post', proxy_post),
        ('proxy_request', proxy_request),
        ('txt_exception', txt_exception),
        ('txt_not_found', txt_not_found),
        ('websocket_exception', websocket_exception),
        ('timing.begin', timing_begin),
        ('timing.elapsed', timing_elapsed),
        ('timing.rps', timing_rps),
        ('timing.server_timing', timing_server_timing),
    ]:
        app.helper(name)(fn)


def csrf_token(ctx: 'Context') -> str:
    """Get a CSRF token for the current session, a new one is generated if necessary.

    The token is masked with a fresh random value every time, to protect against BREACH attacks, but stays valid for the
    whole session.

    .. code-block:: html+jinja

       <meta name="csrf-token" content="{{ csrf_token() }}">
    """
    session = ctx.session
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(20)
    return mask_csrf_token(session['csrf_token'])


def current_route(ctx: 'Context') -> str | None:
    """Get the name of the current route, or `None` if there is none.

    .. code-block:: html+jinja

       <a href="/login"{% if current_route() == 'login' %} class="active"{% endif %}>Login</a>
    """
    if ctx.plan is None or (endpoint := ctx.plan.endpoint) is None:
        return None
    return endpoint.custom_name or endpoint.default_name


async def exception(ctx: 'Context', error: BaseException) -> bool:
    """Render an exception response, or close the WebSocket connection.

    >>> try:
    ...     await ctx.models.users.sync()
    ... except ValueError as error:
    ...     await ctx.exception(error)
    """
    if ctx.is_websocket:
        return await ctx.websocket_exception(error)
    return await ctx.http_exception(error)


async def html_exception(ctx: 'Context', error: BaseException) -> bool:
    """Render an HTML exception page, looks for `exception.<mode>` and `exception` views first.

    >>> await ctx.html_exception(ValueError('Something went wrong!'))
    """
    ctx.stash['exception'] = error
    mode = ctx.app.mode
    status = _error_status(error)
    if await ctx.render(view=f'exception.{mode}', format='html', maybe=True, status=status):
        return True
    if await ctx.render(view='exception', format='html', maybe=True, status=status):
        return True
    if mode == 'development':
        return await _render_debug(ctx, status, exception=ExceptionInfo.from_exception(error))
    return await ctx.render(view='mojo/exception', format='html', status=status)


async def html_not_found(ctx: 'Context') -> bool:
    """Render an HTML not found page, looks for `not_found.<mode>` and `not_found` views first.

    >>> await ctx.html_not_found()
    """
    ctx.stash['exception'] = None
    mode = ctx.app.mode
    if await ctx.render(view=f'not_found.{mode}', format='html', maybe=True, status=404):
        return True
    if await ctx.render(view='not_found', format='html', maybe=True, status=404):
        return True
    if mode == 'development':
        return await _render_debug(ctx, 404, routes=_route_rows(ctx.app.router.children))
    return await ctx.render(view='mojo/not_found', format='html', status=404)


async def http_exception(ctx: 'Context', error: BaseException) -> bool:
    """Log an exception and render a response in the current exception format (`html`, `json`, or `txt`).

    >>> await ctx.http_exception(HTTPError(400, 'Invalid input'))
    """
    status = _error_status(error)

    # Client errors are not worth a stack trace
    if status < 500:
        ctx.log.debug(str(error))
    else:
        ctx.log.error('Server error', exc_info=error)

    # Headers describing content that was never sent, like when the session could not be stored, do not fit the error
    ctx.res.headers.remove('Content-Encoding').remove('Content-Length')

    # Do not wait for the rest of a request body that is too large
    if status == 413:
        ctx.res.set('Connection', 'close')

    # "raise HTTPError(404)" is the same as a route that does not exist
    if status == 404:
        return await ctx.not_found()

    match ctx.exception_format:
        case 'txt':
            return await ctx.txt_exception(error)
        case 'json':
            return await ctx.json_exception(error)
        case _:
            return await ctx.html_exception(error)


async def include(
    ctx: 'Context',
    view: str,
    /,
    *,
    format: str | None = None,
    variant: str | None = None,
    layout: str | None = None,
    engine: str | None = None,
    **stash: Any,
) -> Markup:
    """Render a partial view, stash values can be passed as keyword arguments.

    .. code-block:: html+jinja

       {{ include('partials/menu', active='home') }}
    """
    rendered = await ctx.render_to_string(view, format=format, variant=variant, layout=layout, engine=engine, **stash)
    return rendered or Markup('')


def inspect(ctx: 'Context', value: Any) -> str:
    """Pretty print a value for debugging.

    >>> ctx.inspect({'user': 'sri', 'roles': ['admin']})
    "{'roles': ['admin'], 'user': 'sri'}"
    """
    return pprint.pformat(value)


def is_fresh(ctx: 'Context', *, etag: str | None = None, last_modified: datetime | None = None) -> bool:
    """Check freshness of the request with `ETag` and `Last-Modified` values, they will also be set as headers.

    >>> if ctx.is_fresh(etag='abc321'):
    ...     return await ctx.res.status(304).send()
    """
    return ctx.app.static.is_fresh(ctx, etag=etag, last_modified=last_modified)


async def json_exception(ctx: 'Context', error: BaseException) -> bool:
    """Render a JSON exception response, with details in development mode.

    >>> await ctx.json_exception(ValueError('Something went wrong!'))
    """
    status = _error_status(error)
    if ctx.app.mode == 'development':
        details = {
            'message': str(error),
            'name': type(error).__name__,
            'stack': ''.join(traceback.format_exception(error)),
        }
        return await ctx.render(json={'error': details}, pretty=True, status=status)
    return await ctx.render(json={'error': {'message': status_message(status)}}, pretty=True, status=status)


async def json_not_found(ctx: 'Context') -> bool:
    """Render a JSON not found response.

    >>> await ctx.json_not_found()
    """
    return await ctx.render(json={'error': {'message': 'Not Found'}}, pretty=True, status=404)


async def not_found(ctx: 'Context') -> bool:
    """Render a not found response in the current exception format.

    >>> if user is None:
    ...     return await ctx.not_found()
    """
    match ctx.exception_format:
        case 'txt':
            return await ctx.txt_not_found()
        case 'json':
            return await ctx.json_not_found()
        case _:
            return await ctx.html_not_found()


async def proxy_get(ctx: 'Context', url: str, **options: Unpack['RequestKwargs']) -> None:
    """Proxy a `GET` request to another server and stream the response back to the client.

    >>> await ctx.proxy_get('https://mojolicious.org')
    """
    await proxy_request(ctx, 'GET', url, **options)


async def proxy_post(ctx: 'Context', url: str, **options: Unpack['RequestKwargs']) -> None:
    """Proxy a `POST` request to another server and stream the response back to the client.

    >>> await ctx.proxy_post('https://example.com/search', form={'q': 'mojo'})
    """
    await proxy_request(ctx, 'POST', url, **options)


async def proxy_request(ctx: 'Context', method: str, url: str, **options: Unpack['RequestKwargs']) -> None:
    """Proxy a request to another server and stream the response back to the client.

    Options are the same as for `ctx.ua.request()`. Request headers, including cookies, have to be forwarded explicitly.

    >>> token = {'Authorization': ctx.req.get('Authorization') or ''}
    >>> await ctx.proxy_request('PUT', 'https://example.com/upload', headers=token, body=ctx.req)
    """
    options['stream'] = True
    # Cookies belong to the client and not the application
    options.setdefault('with_jar', False)
    upstream = await ctx.ua.request(method, url, **options)
    # The connection has to be released even if the content is never used, like after exceptions in hooks
    ctx.on_finish(upstream.close)
    headers = upstream.headers.copy().dehop()
    is_head = ctx.req.method == 'HEAD'
    # The user agent has already decompressed the content, responses to HEAD requests have none, so their headers
    # still describe the upstream content
    if not is_head:
        headers.remove('Content-Encoding').remove('Content-Length')
    res = ctx.res.status(upstream.status)
    for name, value in headers:
        res.append(name, value)
    # Responses to HEAD requests have no body, so the upstream connection would never be released
    if is_head:
        await upstream.close()
        return await res.send()
    await res.send(upstream)


def timing_begin(ctx: 'Context', name: str) -> None:
    """Start a named timer.

    >>> ctx.timing.begin('db')
    >>> ctx.timing.server_timing('db', 'Database', ctx.timing.elapsed('db'))
    """
    ctx.stash.setdefault('mojo.timing', {})[name] = time.perf_counter()


def timing_elapsed(ctx: 'Context', name: str) -> float | None:
    """Get the seconds elapsed since a named timer was started, or `None` if there is no such timer.

    >>> ctx.timing.begin('db')
    >>> elapsed = ctx.timing.elapsed('db')
    """
    if (started := ctx.stash.get('mojo.timing', {}).get(name)) is None:
        return None
    return time.perf_counter() - started


def timing_rps(ctx: 'Context', seconds: float) -> float | None:
    """Calculate how many requests could be performed in one second, if every one took this many seconds.

    The return value is `None` for zero seconds.

    >>> ctx.timing.rps(0.001)
    1000.0
    """
    return None if seconds == 0 else 1 / seconds


def timing_server_timing(
    ctx: 'Context', metric: str, description: str | None = None, duration: float | None = None
) -> None:
    """Add a metric to the `Server-Timing` response header, the duration is in seconds.

    >>> ctx.timing.server_timing('miss')
    >>> ctx.timing.server_timing('db', 'Database', 0.0001)
    >>> ctx.res.headers.get_all('Server-Timing')
    ['miss, db;desc="Database";dur=0.1']
    """
    value = metric
    if description is not None:
        value += f';desc="{description}"'
    if duration is not None:
        value += f';dur={duration * 1000:.3f}'.rstrip('0').rstrip('.')
    ctx.res.append('Server-Timing', value)


def set_signed_cookie(ctx: 'Context', name: str, value: str, **options: Unpack['CookieOptions']) -> None:
    """Set a cookie signed with the first of the application secrets.

    Options are the same as for `ctx.res.set_cookie()`.

    >>> ctx.set_signed_cookie('user', 'sri', http_only=True)
    """
    ctx.res.set_cookie(name, sign(ctx.app.secrets[0], name, value), **options)


def signed_cookie(ctx: 'Context', name: str) -> str | None:
    """Get the value of a signed cookie, or `None` if its signature cannot be verified.

    All of the application secrets are tried.

    >>> user = ctx.signed_cookie('user')
    """
    cookie = ctx.req.cookies.get(name)
    return None if cookie is None else verify(ctx.app.secrets, name, cookie)


async def txt_exception(ctx: 'Context', error: BaseException) -> bool:
    """Render a plain text exception response, with a stack trace in development mode.

    >>> await ctx.txt_exception(ValueError('Something went wrong!'))
    """
    status = _error_status(error)
    if ctx.app.mode == 'development':
        return await ctx.render(text=''.join(traceback.format_exception(error)), status=status)
    return await ctx.render(text=status_message(status), status=status)


async def txt_not_found(ctx: 'Context') -> bool:
    """Render a plain text not found response.

    >>> await ctx.txt_not_found()
    """
    return await ctx.render(text='Not Found', status=404)


async def websocket_exception(ctx: 'Context', error: BaseException) -> bool:
    """Log an exception and close the WebSocket connection, or deny the handshake if it was not established.

    >>> await ctx.websocket_exception(ValueError('Something went wrong!'))
    """
    ctx.log.error('WebSocket error', exc_info=error)
    if (ws := ctx.ws) is not None:
        await ws.close(1011)
    elif not ctx.res.is_sent:
        await ctx.res.status(_error_status(error)).send()
    return False


def _error_status(error: BaseException) -> int:
    if isinstance(error, HTTPError) and 400 <= error.status <= 599:
        return error.status
    return 500


async def _or_error(fn: Callable[[], Any]) -> Any:
    # The debug page has to work even if this is what caused the exception
    try:
        return await maybe_await(fn())
    except Exception as error:
        return f'{type(error).__name__}: {error}'


async def _render_debug(ctx: 'Context', status: int, **data: Any) -> bool:
    app, req = ctx.app, ctx.req

    async def params() -> dict[str, str]:
        return (await ctx.params()).to_dict()

    data['request'] = {
        'Request ID': req.request_id,
        'Method': req.method,
        'URL': req.url,
        'Base URL': req.base_url,
        # The request body might be invalid, too large or have been consumed already
        'Parameters': await _or_error(params),
        'Stash': {name: value for name, value in ctx.stash.items() if name != 'exception'},
        # Loading the session with "ctx.session" would also store it again
        'Session': ctx.session if ctx.is_session_active else await _or_error(lambda: app.session.load(ctx) or {}),
    }
    data['application'] = {
        'Python': f'{platform.python_version()} ({sys.platform})',
        'Mojolicious': __version__,
        'Home': str(app.home),
    }
    data['more'] = {
        'View paths': [str(path) for path in app.renderer.view_paths],
        'Static paths': [str(path) for path in app.static.public_paths],
        'Controller namespaces': app.router.namespaces,
        'Config': app.config,
        'Moniker': app.moniker,
        'Name': sys.argv[0],
        'Executable': sys.executable,
        'PID': os.getpid(),
        'Time': time.ctime(),
    }
    data['log'] = [
        entry for handler in app.log.handlers if isinstance(handler, LogHistory) for entry in handler.entries
    ]
    data['version'] = __version__
    return await ctx.render(view='mojo/debug', format='html', status=status, debug=data)


def _route_rows(routes: list['Route'], depth: int = 0, parent: str = '') -> list[RouteRow]:
    rows: list[RouteRow] = []
    for route in routes:
        pattern = route.pattern
        path = parent + pattern.unparsed
        rows.append(
            RouteRow(
                parts=_PLACEHOLDER_RE.split(pattern.unparsed or '/'),
                path=path or '/',
                depth=depth,
                methods='WebSocket' if route.is_websocket else ', '.join(route.methods),
                name=route.custom_name or route.default_name,
                custom_name=route.custom_name is not None,
                regex=pattern.describe(is_endpoint=route.is_endpoint),
            )
        )
        rows.extend(_route_rows(route.children, depth + 1, path))
    return rows
