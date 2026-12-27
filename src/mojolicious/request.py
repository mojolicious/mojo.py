"""Server-side HTTP request."""

import base64
import binascii
import itertools
import os
import re
from collections.abc import AsyncIterator, Mapping

from mojolicious.body import Body, empty_stream
from mojolicious.cookie import parse_cookie
from mojolicious.headers import Headers
from mojolicious.params import Params

_request_ids = itertools.count(1)


def _base36(number: int) -> str:
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    result = ''
    while number:
        number, rest = divmod(number, 36)
        result = digits[rest] + result
    return result.rjust(6, '0')


class ServerRequest(Body):
    """HTTP request received by the server.

    >>> method = ctx.req.method
    >>> agent = ctx.req.get('User-Agent')
    >>> page = ctx.req.query.get('page')
    >>> data = await ctx.req.json()
    """

    def __init__(
        self,
        *,
        method: str,
        path: str,
        query_string: str = '',
        headers: Headers | None = None,
        body: AsyncIterator[bytes] | None = None,
        base_path: str = '',
        is_secure: bool = False,
        is_websocket: bool = False,
        remote_address: str | None = None,
    ) -> None:
        super().__init__(headers if headers is not None else Headers(), body if body is not None else empty_stream())
        self.method = method
        """Request method.

        >>> if ctx.req.method == 'POST':
        ...     form = await ctx.req.form()
        """

        self.path = path
        """Path of the request, without the base path.

        >>> is_api = ctx.req.path.startswith('/api/')
        """

        self.query_string = query_string
        """Query string that has not been parsed yet.

        >>> app.new_mock_context(path='/search?q=mojo').req.query_string
        'q=mojo'
        """

        self.base_path = base_path
        """Path the application has been mounted under, or an empty string.

        >>> root = ctx.req.base_path + '/'
        """

        self.is_secure = is_secure
        """Check if the connection is secure.

        >>> if not ctx.req.is_secure:
        ...     await ctx.redirect_to('https://example.com' + ctx.req.url)
        """

        self.is_websocket = is_websocket
        """Check if the request is a WebSocket handshake.

        >>> ctx.req.is_websocket
        False
        """

        self.remote_address = remote_address
        """Address of the client, see `ip`.

        >>> address = ctx.req.remote_address
        """

        self.request_id = f'{os.getpid()}-{_base36(next(_request_ids) & 0x7FFFFFFF)}'
        """Unique identifier of the request, also used for log messages.

        >>> ctx.res.set('X-Request-ID', ctx.req.request_id)
        """

        self._cookies: dict[str, str] | None = None
        self._query: Params | None = None

    @property
    def base_url(self) -> str:
        """Protocol and host of the request, without the base path.

        >>> ctx = app.new_mock_context(headers=[('Host', 'example.com')])
        >>> ctx.req.base_url
        'http://example.com'
        """
        return f'{self.protocol}://{self.get("Host") or ""}'

    @property
    def cookies(self) -> Mapping[str, str]:
        """Request cookies.

        >>> ctx.req.cookies.get('user')

        >>> names = list(ctx.req.cookies)
        """
        if self._cookies is None:
            # HTTP/2 clients can split cookies into multiple headers, which have to be joined with semicolons (RFC 9113)
            self._cookies = parse_cookie('; '.join(self.headers.get_all('Cookie')))
        return self._cookies

    @property
    def ip(self) -> str | None:
        """Client IP address, reverse proxy headers are handled by the ASGI server (like `server --proxy`).

        >>> ctx.log.info(f'Request from {ctx.req.ip}')
        """
        return self.remote_address

    @property
    def protocol(self) -> str:
        """Request protocol, `http` or `https`.

        >>> ctx.req.protocol
        'http'
        """
        return 'https' if self.is_secure else 'http'

    @property
    def query(self) -> Params:
        """Query parameters.

        >>> page = ctx.req.query.get('page', '1')
        >>> tags = ctx.req.query.get_all('tag')
        """
        if self._query is None:
            self._query = Params(self.query_string)
        return self._query

    @property
    def url(self) -> str:
        """Request target with path and query string.

        >>> app.new_mock_context(path='/search?q=mojo').req.url
        '/search?q=mojo'
        """
        return self.base_path + self.path + (f'?{self.query_string}' if self.query_string else '')

    @property
    def userinfo(self) -> str | None:
        """Basic authentication credentials, or `None` if there are none.

        >>> ctx = app.new_mock_context(headers=[('Authorization', 'Basic c3JpOnNlY3IzdA==')])
        >>> ctx.req.userinfo
        'sri:secr3t'
        """
        auth = self.get('Authorization')
        if auth is None or (match := re.match(r'basic\s+(\S+)\s*$', auth, re.IGNORECASE)) is None:
            return None
        try:
            return base64.b64decode(match.group(1), validate=True).decode('utf-8', errors='replace')
        except binascii.Error:
            return None
