"""Server-side HTTP response."""

from collections.abc import AsyncIterable, Awaitable, Callable
from datetime import datetime
from typing import TYPE_CHECKING, TypedDict

from mojolicious.cookie import SameSite, stringify_cookie
from mojolicious.headers import Headers

if TYPE_CHECKING:
    from mojolicious.context import Context
    from mojolicious.websocket import WebSocket

type ResponseBody = str | bytes | AsyncIterable[bytes] | None
type Sender = Callable[['ServerResponse', ResponseBody], Awaitable[None]]
# Accept a WebSocket handshake with JSON mode and subprotocol
type Upgrade = Callable[[bool, str | None], Awaitable['WebSocket']]


class CookieOptions(TypedDict, total=False):
    """Keyword arguments for `ServerResponse.set_cookie()`."""

    domain: str | None
    expires: datetime | None
    http_only: bool
    max_age: int | None
    path: str | None
    partitioned: bool
    same_site: SameSite | None
    secure: bool


class ServerResponse:
    """HTTP response to be sent by the server, most methods can be chained.

    >>> await ctx.res.status(201).type('text/plain').send('Created!')
    """

    def __init__(self, sender: Sender, upgrade: Upgrade | None = None) -> None:
        self.headers = Headers()
        # Hooks and the session only run once, even if they fail and an exception page is sent instead
        self.is_finished = False
        self.is_sent = False
        self.status_code = 200
        self.upgrade = upgrade
        self._ctx: Context | None = None
        self._sender = sender

    def append(self, name: str, value: str) -> 'ServerResponse':
        """Append a header value."""
        self.headers.append(name, value)
        return self

    def bind_context(self, ctx: 'Context') -> None:
        """Bind the response to a context, used by the framework."""
        self._ctx = ctx

    def length(self, length: int) -> 'ServerResponse':
        """Set the `Content-Length` header."""
        return self.set('Content-Length', str(length))

    async def send(self, body: ResponseBody = None) -> None:
        """Send the response, the body can be a string, bytes, or an async iterable of bytes for streaming."""
        if self.is_sent:
            return

        if (ctx := self._ctx) is not None and not self.is_finished:
            self.is_finished = True
            app = ctx.app
            if (new_body := await app.hooks.run_hook('send:before', ctx, body)) is not None:
                body = new_body
            if ctx.is_session_active:
                app.session.store(ctx, ctx.session)
            # Hooks can send a different response themselves
            if self.is_sent:
                return

        self.is_sent = True
        await self._sender(self, body)

    def set(self, name: str, value: str) -> 'ServerResponse':
        """Set a header value."""
        self.headers.set(name, value)
        return self

    def set_cookie(
        self,
        name: str,
        value: str,
        *,
        domain: str | None = None,
        expires: datetime | None = None,
        http_only: bool = False,
        max_age: int | None = None,
        path: str | None = None,
        partitioned: bool = False,
        same_site: SameSite | None = None,
        secure: bool = False,
    ) -> 'ServerResponse':
        """Add a `Set-Cookie` header."""
        # Browsers silently ignore larger cookies
        if len(value) > 4096 and (ctx := self._ctx) is not None:
            ctx.log.error(f'Cookie "{name}" is bigger than 4KiB')
        cookie = stringify_cookie(
            name,
            value,
            domain=domain,
            expires=expires,
            http_only=http_only,
            max_age=max_age,
            path=path,
            partitioned=partitioned,
            same_site=same_site,
            secure=secure,
        )
        return self.append('Set-Cookie', cookie)

    def status(self, code: int) -> 'ServerResponse':
        """Set the status code."""
        self.status_code = code
        return self

    def type(self, content_type: str) -> 'ServerResponse':
        """Set the `Content-Type` header."""
        return self.set('Content-Type', content_type)
