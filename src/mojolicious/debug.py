"""Wire debugging for the web server and the user agent.

Set the `MOJO_SERVER_DEBUG` or `MOJO_CLIENT_DEBUG` environment variables to see everything they send and receive on
STDERR.

The debug classes are only used when the environment variables are set, so there is no overhead otherwise.
"""

import asyncio
import os
import re
import sys
import warnings
from typing import Any, cast

import httpcore2
from uvicorn.protocols.http.auto import AutoHTTPProtocol

_ESCAPE_RE = re.compile(r'[\x00-\x09\x0b-\x1f\x7f\x80-\x9f]')


def client_debug() -> bool:
    """Check if the `MOJO_CLIENT_DEBUG` environment variable is set."""
    return os.environ.get('MOJO_CLIENT_DEBUG', '') not in ('', '0')


def server_debug() -> bool:
    """Check if the `MOJO_SERVER_DEBUG` environment variable is set."""
    return os.environ.get('MOJO_SERVER_DEBUG', '') not in ('', '0')


def debug_client(client: Any) -> None:
    """Show all data sent and received by an `httpx2.AsyncClient`.

    This relies on internals of httpx2 and httpcore2, so it warns instead of failing if they ever change.
    """
    for transport in [getattr(client, '_transport', None), *getattr(client, '_mounts', {}).values()]:
        if transport is None:
            continue
        pool = getattr(transport, '_pool', None)
        backend = getattr(pool, '_network_backend', None)
        if not isinstance(backend, httpcore2.AsyncNetworkBackend):
            warnings.warn('MOJO_CLIENT_DEBUG is not supported by this httpx2 version', RuntimeWarning, stacklevel=2)
            return
        pool._network_backend = _ClientBackend(backend)  # pyright: ignore[reportOptionalMemberAccess]


def _log(direction: str, peer: str, data: bytes) -> None:
    text = _ESCAPE_RE.sub(lambda match: f'\\x{ord(match.group()):02x}', data.decode('latin-1'))
    sys.stderr.write(f'-- {direction} ({peer})\n{text}\n')
    sys.stderr.flush()


def _peer(address: Any) -> str:
    return f'{address[0]}:{address[1]}' if isinstance(address, tuple) else str(address)


class DebugHTTPProtocol(AutoHTTPProtocol):
    """uvicorn HTTP protocol showing all data sent and received, including WebSocket frames after an upgrade."""

    def connection_made(self, transport: Any) -> None:
        self._mojo_peer = _peer(transport.get_extra_info('peername'))
        super().connection_made(cast(asyncio.BaseTransport, _ServerTransport(transport, self._mojo_peer)))

    def data_received(self, data: bytes) -> None:
        _log('Server <<< Client', self._mojo_peer, data)
        super().data_received(data)


class _ServerTransport:
    def __init__(self, transport: Any, peer: str) -> None:
        self._transport = transport
        self._peer = peer

    def __getattr__(self, name: str) -> Any:
        return getattr(self._transport, name)

    def set_protocol(self, protocol: Any) -> None:
        # Protocols that take over the connection, like WebSockets, receive data directly from the transport
        self._transport.set_protocol(_ServerProtocol(protocol, self._peer))

    def write(self, data: bytes) -> None:
        _log('Server >>> Client', self._peer, data)
        self._transport.write(data)


class _ServerProtocol:
    def __init__(self, protocol: Any, peer: str) -> None:
        self._protocol = protocol
        self._peer = peer

    def __getattr__(self, name: str) -> Any:
        return getattr(self._protocol, name)

    def data_received(self, data: bytes) -> None:
        _log('Server <<< Client', self._peer, data)
        self._protocol.data_received(data)


class _ClientBackend(httpcore2.AsyncNetworkBackend):
    def __init__(self, backend: httpcore2.AsyncNetworkBackend) -> None:
        self._backend = backend

    async def connect_tcp(self, host: str, port: int, *args: Any, **kwargs: Any) -> httpcore2.AsyncNetworkStream:
        return _ClientStream(await self._backend.connect_tcp(host, port, *args, **kwargs), f'{host}:{port}')

    async def connect_unix_socket(self, path: str, *args: Any, **kwargs: Any) -> httpcore2.AsyncNetworkStream:
        return _ClientStream(await self._backend.connect_unix_socket(path, *args, **kwargs), path)

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class _ClientStream(httpcore2.AsyncNetworkStream):
    def __init__(self, stream: httpcore2.AsyncNetworkStream, peer: str) -> None:
        self._stream = stream
        self._peer = peer

    async def aclose(self) -> None:
        await self._stream.aclose()

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        data = await self._stream.read(max_bytes, timeout)
        if data:
            _log('Client <<< Server', self._peer, data)
        return data

    async def start_tls(self, *args: Any, **kwargs: Any) -> httpcore2.AsyncNetworkStream:
        # Everything after the handshake is shown decrypted
        return _ClientStream(await self._stream.start_tls(*args, **kwargs), self._peer)

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        if buffer:
            _log('Client >>> Server', self._peer, buffer)
        await self._stream.write(buffer, timeout)
