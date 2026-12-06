"""WebSocket connections."""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from mojolicious.events import EventEmitter

type Receive = Callable[[], Awaitable[Any]]
type Send = Callable[[Any], Awaitable[None]]


class WebSocketClosed(Exception):
    """WebSocket connection has been closed."""

    def __init__(self, code: int, reason: str = '') -> None:
        super().__init__(f'WebSocket closed with code {code}')
        self.code = code
        self.reason = reason


class WebSocket(EventEmitter):
    """Established WebSocket connection, can be used as an async iterator over incoming messages.

    Messages are strings for text frames and bytes for binary frames, or decoded values in JSON mode. Instead of
    iterating, a `message` event listener can be used too.

    >>> async for message in ws:
    ...     await ws.send(f'echo: {message}')
    """

    def __init__(self, receive: Receive, send: Send, *, json_mode: bool = False) -> None:
        super().__init__()
        self.close_code: int | None = None
        self.close_reason = ''
        self.json_mode = json_mode
        self.protocol: str | None = None
        self._receive = receive
        self._send = send

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._messages()

    @property
    def is_closed(self) -> bool:
        """Check if the connection has been closed."""
        return self.close_code is not None

    async def close(self, code: int = 1000, reason: str = '') -> None:
        """Close the connection."""
        if self.is_closed:
            return
        if await self._transmit({'type': 'websocket.close', 'code': code, 'reason': reason}):
            await self._closed(code, reason)

    async def receive(self) -> Any:
        """Wait for the next message, raises `WebSocketClosed` if the connection has been closed."""
        while True:
            if self.is_closed:
                raise WebSocketClosed(self.close_code or 1005, self.close_reason)
            message = await self._receive()
            if message['type'] == 'websocket.disconnect':
                await self._closed(message.get('code', 1005), message.get('reason') or '')
                continue
            data: str | bytes = text if (text := message.get('text')) is not None else message.get('bytes') or b''
            if not self.json_mode:
                return data
            try:
                return json.loads(data)
            # Broken (or too deeply nested) messages are a client error, not a server error (1007 is for invalid data)
            except (ValueError, RecursionError):
                await self.close(1007, 'Invalid JSON')
                raise WebSocketClosed(1007, 'Invalid JSON') from None

    async def send(self, message: Any) -> None:
        """Send a message, strings are sent as text frames and bytes as binary frames, or anything in JSON mode."""
        if self.is_closed:
            raise WebSocketClosed(self.close_code or 1005, self.close_reason)
        if self.json_mode:
            message = json.dumps(message, ensure_ascii=False)
        frame = {'bytes': message} if isinstance(message, bytes) else {'text': str(message)}
        if not await self._transmit({'type': 'websocket.send', **frame}):
            raise WebSocketClosed(1006)

    async def _closed(self, code: int, reason: str) -> None:
        self.close_code = int(code)
        self.close_reason = reason
        await self.emit('close', self.close_code, reason)

    async def _messages(self) -> AsyncIterator[Any]:
        while True:
            try:
                message = await self.receive()
            except WebSocketClosed:
                return
            yield message

    async def _transmit(self, message: dict[str, Any]) -> bool:
        try:
            await self._send(message)
        except OSError:
            # ASGI servers raise OSError subclasses for connections that are already gone
            await self._closed(1006, '')
            return False
        return True

    async def listen(self) -> None:
        """Dispatch incoming messages to `message` event listeners until the connection is closed."""
        async for message in self:
            await self.emit('message', message)
