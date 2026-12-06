"""Default helpers."""

import linecache
import pprint
import secrets
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Unpack

from markupsafe import Markup

from mojolicious.session import sign, verify
from mojolicious.util import HTTPError, status_message
from mojolicious.validator import mask_csrf_token

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context
    from mojolicious.response import CookieOptions
    from mojolicious.router import Route
    from mojolicious.user_agent import RequestKwargs


@dataclass(slots=True)
class ExceptionInfo:
    """Information about an exception for the debug page."""

    message: str
    frames: list[str]
    line: int | None
    context: list[tuple[int, str]]

    @classmethod
    def from_exception(cls, error: BaseException, lines: int = 3) -> 'ExceptionInfo':
        message = ''.join(traceback.format_exception_only(error)).strip()
        stack = traceback.extract_tb(error.__traceback__)
        frames = [f'File "{frame.filename}", line {frame.lineno}, in {frame.name}' for frame in reversed(stack)]
        if not stack or (number := stack[-1].lineno) is None:
            return cls(message, frames, None, [])
        filename = stack[-1].filename
        context = [
            (num, linecache.getline(filename, num).rstrip('\n'))
            for num in range(max(number - lines, 1), number + lines + 1)
            if linecache.getline(filename, num)
        ]
        return cls(message, frames, number, context)


@dataclass(slots=True)
class RouteRow:
    """Route information for the debug page."""

    pattern: str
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
    """Get a CSRF token for the current session, a new one is generated if necessary. The token is masked with a fresh
    random value every time, to protect against BREACH attacks, but stays valid for the whole session."""
    session = ctx.session
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(20)
    return mask_csrf_token(session['csrf_token'])


def current_route(ctx: 'Context') -> str | None:
    """Get the name of the current route."""
    if ctx.plan is None or (endpoint := ctx.plan.endpoint) is None:
        return None
    return endpoint.custom_name or endpoint.default_name


async def exception(ctx: 'Context', error: BaseException) -> bool:
    """Render an exception response, or close the WebSocket connection."""
    if ctx.is_websocket:
        return await ctx.websocket_exception(error)
    return await ctx.http_exception(error)


async def html_exception(ctx: 'Context', error: BaseException) -> bool:
    """Render an HTML exception page, looks for `exception.<mode>` and `exception` views first."""
    ctx.stash['exception'] = error
    mode = ctx.app.mode
    status = _error_status(error)
    if await ctx.render(view=f'exception.{mode}', format='html', maybe=True, status=status):
        return True
    if await ctx.render(view='exception', format='html', maybe=True, status=status):
        return True
    if mode == 'development':
        info = ExceptionInfo.from_exception(error)
        return await ctx.render(view='mojo/debug', format='html', status=status, exception_info=info)
    return await ctx.render(view='mojo/exception', format='html', status=status)


async def html_not_found(ctx: 'Context') -> bool:
    """Render an HTML not found page, looks for `not_found.<mode>` and `not_found` views first."""
    ctx.stash['exception'] = None
    mode = ctx.app.mode
    if await ctx.render(view=f'not_found.{mode}', format='html', maybe=True, status=404):
        return True
    if await ctx.render(view='not_found', format='html', maybe=True, status=404):
        return True
    if mode == 'development':
        routes = _route_rows(ctx.app.router.children)
        return await ctx.render(view='mojo/debug', format='html', status=404, routes=routes)
    return await ctx.render(view='mojo/not_found', format='html', status=404)


async def http_exception(ctx: 'Context', error: BaseException) -> bool:
    """Log an exception and render a response in the current exception format (`html`, `json`, or `txt`)."""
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

    >>> {{ include('partials/menu', active='home') }}
    """
    rendered = await ctx.render_to_string(view, format=format, variant=variant, layout=layout, engine=engine, **stash)
    return rendered or Markup('')


def inspect(ctx: 'Context', value: Any) -> str:
    """Pretty print a value for debugging."""
    return pprint.pformat(value)


def is_fresh(ctx: 'Context', *, etag: str | None = None, last_modified: datetime | None = None) -> bool:
    """Check freshness of the request with `ETag` and `Last-Modified` values, they will also be set as headers.

    >>> if ctx.is_fresh(etag='abc321'):
    ...     return await ctx.res.status(304).send()
    """
    return ctx.app.static.is_fresh(ctx, etag=etag, last_modified=last_modified)


async def json_exception(ctx: 'Context', error: BaseException) -> bool:
    """Render a JSON exception response, with details in development mode."""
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
    """Render a JSON not found response."""
    return await ctx.render(json={'error': {'message': 'Not Found'}}, pretty=True, status=404)


async def not_found(ctx: 'Context') -> bool:
    """Render a not found response in the current exception format."""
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
    """Proxy a `POST` request to another server and stream the response back to the client."""
    await proxy_request(ctx, 'POST', url, **options)


async def proxy_request(ctx: 'Context', method: str, url: str, **options: Unpack['RequestKwargs']) -> None:
    """Proxy a request to another server and stream the response back to the client, options are the same as for
    `ctx.ua.request()`."""
    options['stream'] = True
    upstream = await ctx.ua.request(method, url, **options)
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
    """Seconds elapsed since a named timer was started."""
    if (started := ctx.stash.get('mojo.timing', {}).get(name)) is None:
        return None
    return time.perf_counter() - started


def timing_rps(ctx: 'Context', seconds: float) -> float | None:
    """Requests per second for a duration."""
    return None if seconds == 0 else 1 / seconds


def timing_server_timing(
    ctx: 'Context', metric: str, description: str | None = None, duration: float | None = None
) -> None:
    """Add a metric to the `Server-Timing` response header, the duration is in seconds."""
    value = metric
    if description is not None:
        value += f';desc="{description}"'
    if duration is not None:
        value += f';dur={duration * 1000:.3f}'.rstrip('0').rstrip('.')
    ctx.res.append('Server-Timing', value)


def set_signed_cookie(ctx: 'Context', name: str, value: str, **options: Unpack['CookieOptions']) -> None:
    """Set a cookie signed with the first of the application secrets, options are the same as for
    `ctx.res.set_cookie()`.

    >>> ctx.set_signed_cookie('user', 'sri', http_only=True)
    """
    ctx.res.set_cookie(name, sign(ctx.app.secrets[0], name, value), **options)


def signed_cookie(ctx: 'Context', name: str) -> str | None:
    """Get the value of a signed cookie, if its signature can be verified with one of the application secrets."""
    cookie = ctx.req.cookies.get(name)
    return None if cookie is None else verify(ctx.app.secrets, name, cookie)


async def txt_exception(ctx: 'Context', error: BaseException) -> bool:
    """Render a plain text exception response, with a stack trace in development mode."""
    status = _error_status(error)
    if ctx.app.mode == 'development':
        return await ctx.render(text=''.join(traceback.format_exception(error)), status=status)
    return await ctx.render(text=status_message(status), status=status)


async def txt_not_found(ctx: 'Context') -> bool:
    """Render a plain text not found response."""
    return await ctx.render(text='Not Found', status=404)


async def websocket_exception(ctx: 'Context', error: BaseException) -> bool:
    """Log an exception and close the WebSocket connection, or deny the handshake if it was not established."""
    ctx.log.error('WebSocket error', exc_info=error)
    if (ws := ctx.ws) is not None:
        await ws.close(1011)
    elif not ctx.res.is_sent:
        await ctx.res.status(500).send()
    return False


def _error_status(error: BaseException) -> int:
    if isinstance(error, HTTPError) and 400 <= error.status <= 599:
        return error.status
    return 500


def _route_rows(routes: list['Route'], depth: int = 0) -> list[RouteRow]:
    rows: list[RouteRow] = []
    for route in routes:
        pattern = route.pattern
        unparsed = pattern.unparsed or '/'
        rows.append(
            RouteRow(
                pattern='  ' * depth + ('+' if depth > 0 else '') + unparsed,
                methods=', '.join(route.methods) or '*',
                name=route.custom_name or route.default_name,
                custom_name=route.custom_name is not None,
                regex=pattern.describe(is_endpoint=route.is_endpoint),
            )
        )
        rows.extend(_route_rows(route.children, depth + 1))
    return rows
