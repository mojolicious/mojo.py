"""User agent response."""

from collections.abc import AsyncIterator

import httpx2

from mojolicious.body import Body
from mojolicious.headers import Headers
from mojolicious.sse import EVENT_END_RE, SSEEvent, parse_event


class UserAgentError(Exception):
    """Connection error, timeout, protocol error, or WebSocket handshake failure."""


class UserAgentResponse(Body):
    """HTTP response received by the user agent.

    >>> res = await app.ua.get('https://mojolicious.org')
    >>> title = (await res.html()).at('title').text()
    """

    def __init__(self, response: 'httpx2.Response') -> None:
        headers = Headers((name.decode('latin-1'), value.decode('latin-1')) for name, value in response.headers.raw)
        super().__init__(headers, _stream(response))
        # Content has already been decompressed
        self.auto_decompress = False
        # Like Perl's Mojo::Transaction::HTTP::is_empty
        status = response.status_code
        self._is_empty = response.request.method == 'HEAD' or status < 200 or status in (204, 304)
        self.http_version = response.http_version
        self.status = response.status_code
        self.status_message = response.reason_phrase
        self.url = str(response.url)
        self._response = response

    def __repr__(self) -> str:
        return f'<UserAgentResponse [{self.status}]>'

    async def close(self) -> None:
        """Close the response without reading the rest of the body."""
        await super().close()
        await self._response.aclose()

    @property
    def is_client_error(self) -> bool:
        """Check if the response has a `4xx` status code."""
        return 400 <= self.status < 500

    @property
    def is_error(self) -> bool:
        """Check if the response has a `4xx` or `5xx` status code."""
        return 400 <= self.status < 600

    @property
    def is_redirect(self) -> bool:
        """Check if the response has a `3xx` status code."""
        return 300 <= self.status < 400

    @property
    def is_server_error(self) -> bool:
        """Check if the response has a `5xx` status code."""
        return 500 <= self.status < 600

    @property
    def is_success(self) -> bool:
        """Check if the response has a `2xx` status code."""
        return 200 <= self.status < 300

    async def sse(self) -> AsyncIterator[SSEEvent]:
        """Iterate over Server-Sent Events, use the `stream=True` request option to receive them as they arrive."""
        # Chunks are only joined once an event is complete, so large events do not get copied over and over
        chunks: list[bytes] = []
        tail = b''
        async for chunk in self:
            chunks.append(chunk)
            # The end of an event can be split across chunks, it is never longer than 4 bytes
            found = EVENT_END_RE.search(tail + chunk[:3]) is not None or EVENT_END_RE.search(chunk) is not None
            tail = (tail + chunk)[-3:]
            if not found:
                continue
            buffer = b''.join(chunks)
            position = 0
            for match in EVENT_END_RE.finditer(buffer):
                event, _ = parse_event(buffer[position : match.end()])
                position = match.end()
                if event is not None:
                    yield event
            chunks = [buffer[position:]]

    def _invalid(self, kind: str) -> Exception:
        return UserAgentError(f'Invalid {kind} in response')

    def _too_large(self) -> Exception:
        return UserAgentError('Maximum response size exceeded')

    @property
    def type(self) -> str | None:
        """Value of the `Content-Type` header."""
        return self.get('Content-Type')


async def _stream(response: 'httpx2.Response') -> AsyncIterator[bytes]:
    try:
        async for chunk in response.aiter_bytes():
            yield chunk
    except httpx2.HTTPError as error:
        raise UserAgentError(str(error)) from error
    finally:
        await response.aclose()
