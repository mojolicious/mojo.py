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
    """HTTP request received by the server."""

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
        self.path = path
        self.query_string = query_string
        self.base_path = base_path
        self.is_secure = is_secure
        self.is_websocket = is_websocket
        self.remote_address = remote_address
        self.request_id = f'{os.getpid()}-{_base36(next(_request_ids) & 0x7FFFFFFF)}'
        self._cookies: dict[str, str] | None = None
        self._query: Params | None = None

    @property
    def base_url(self) -> str:
        """Base URL of the application, like ``https://example.com``."""
        return f'{self.protocol}://{self.get("Host") or ""}'

    @property
    def cookies(self) -> Mapping[str, str]:
        """Request cookies.

        >>> ctx.req.cookies.get('user')
        """
        if self._cookies is None:
            # HTTP/2 clients can split cookies into multiple headers, which have to be joined with semicolons (RFC 9113)
            self._cookies = parse_cookie('; '.join(self.headers.get_all('Cookie')))
        return self._cookies

    @property
    def ip(self) -> str | None:
        """Client IP address, reverse proxy headers are handled by the ASGI server (like `server --proxy`)."""
        return self.remote_address

    @property
    def protocol(self) -> str:
        """Request protocol, `http` or `https`."""
        return 'https' if self.is_secure else 'http'

    @property
    def query(self) -> Params:
        """Query parameters."""
        if self._query is None:
            self._query = Params(self.query_string)
        return self._query

    @property
    def url(self) -> str:
        """Request target with path and query string."""
        return self.base_path + self.path + (f'?{self.query_string}' if self.query_string else '')

    @property
    def userinfo(self) -> str | None:
        """Basic authentication credentials in the form ``user:password``."""
        auth = self.get('Authorization')
        if auth is None or (match := re.match(r'basic\s+(\S+)\s*$', auth, re.IGNORECASE)) is None:
            return None
        try:
            return base64.b64decode(match.group(1), validate=True).decode('utf-8', errors='replace')
        except binascii.Error:
            return None
