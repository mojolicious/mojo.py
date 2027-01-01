"""ASGI adapter, the only module that deals with raw ASGI messages."""

import asyncio
import contextlib
import logging
import tempfile
import time
from collections import deque
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, MutableMapping
from typing import IO, TYPE_CHECKING, Any

from mojolicious.body import CHUNK_SIZE, empty_stream
from mojolicious.headers import Headers
from mojolicious.logger import setup_logging
from mojolicious.request import ServerRequest
from mojolicious.response import ResponseBody, ServerResponse
from mojolicious.util import HTTPError, status_message
from mojolicious.websocket import WebSocket, WebSocketClosed

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context

type Scope = MutableMapping[str, Any]
type Message = MutableMapping[str, Any]
type Receive = Callable[[], Awaitable[Message]]
type Send = Callable[[Message], Awaitable[None]]
type ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_NO_BODY_STATUS = frozenset([204, 304])

# Request body that is read before responses are sent, or buffered while streaming responses wait for a disconnect
BODY_BUFFER_LIMIT = 1024 * 1024


async def handle(app: 'App', scope: Scope, receive: Receive, send: Send) -> None:
    """Handle an ASGI connection."""
    if scope['type'] != 'lifespan':
        for mount in app.mounts:
            if mount.matches(scope):
                return await mount.app(mount.scope(scope), receive, send)

    match scope['type']:
        case 'http':
            await _http(app, scope, receive, send)
        case 'websocket':
            await _websocket(app, scope, receive, send)
        case 'lifespan':
            await _lifespan(app, receive, send)
        case other:
            raise ValueError(f'Unsupported ASGI scope type "{other}"')


async def _http(app: 'App', scope: Scope, receive: Receive, send: Send) -> None:
    streams: list[tuple[asyncio.Task[None], asyncio.Task[None]]] = []

    async def sender(res: ServerResponse, body: ResponseBody) -> None:
        if isinstance(body, AsyncIterable):
            await send(_response_start(res, None))
            stream = asyncio.create_task(_stream(body, send, scope['method'] == 'HEAD'))
            # Actions that are still running, like loops writing Server-Sent Events, get cancelled when the client
            # disconnects
            watcher = asyncio.create_task(inbox.wait_disconnect())
            watcher.add_done_callback(lambda task: task.cancelled() or handler.cancel())
            # Responses to HEAD requests are complete once the headers have been sent, so actions waiting for their
            # content to be sent, like Server-Sent Events, would wait forever
            if scope['method'] == 'HEAD':
                stream.add_done_callback(lambda _: handler.cancel())
            streams.append((stream, watcher))
            return
        # The server closes the connection right after responses that leave the request body unread, so read a
        # bounded amount of it first, to make sure clients get to see responses like "413" (lingering close). Not for
        # streams, they might still be reading the request body themselves
        await _drain(request_body)
        content = body.encode() if isinstance(body, str) else (body or b'')
        await send(_response_start(res, content))
        await send({'type': 'http.response.body', 'body': b'' if scope['method'] == 'HEAD' else content})

    inbox = _Inbox(receive)
    request_body = inbox.body()
    req = _request(scope, request_body, is_websocket=False)
    ctx = app.new_context(req, ServerResponse(sender))
    # Actions can change the limit while they are running
    inbox.limit = lambda: req.max_message_size
    started = time.perf_counter()
    handler = asyncio.create_task(_handle_request(app, ctx))
    try:
        try:
            await asyncio.wait([handler])
        except asyncio.CancelledError:
            handler.cancel()
            raise
        # Exceptions in the exception page, the server sends a "500" response itself
        if not handler.cancelled() and (error := handler.exception()) is not None:
            ctx.log.error('Exception while rendering exception', exc_info=error)

        if streams:
            # Wait for streaming responses to finish, or for the client to disconnect
            stream, watcher = streams[0]
            await asyncio.wait([stream, watcher], return_when=asyncio.FIRST_COMPLETED)
            for task in (stream, watcher):
                if not task.done():
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
            if not stream.cancelled() and (error := stream.exception()) is not None:
                ctx.log.error('Exception while streaming response', exc_info=error)
        res = ctx.res
        ctx.log.trace(f'{res.status_code} {status_message(res.status_code)} ({time.perf_counter() - started:.6f}s)')
        await ctx._finished()  # pyright: ignore[reportPrivateUsage]
    finally:
        # Uploads and unread request body chunks are only available while the request is handled
        inbox.close()
        await req.close()


async def _websocket(app: 'App', scope: Scope, receive: Receive, send: Send) -> None:
    denied: list[bool] = []

    async def sender(res: ServerResponse, body: ResponseBody) -> None:
        denied.append(True)
        content = body.encode() if isinstance(body, str) else body if isinstance(body, bytes) else b''
        if 'websocket.http.response' in scope.get('extensions', {}):
            start = _response_start(res, content)
            await send({**start, 'type': 'websocket.http.response.start'})
            await send({'type': 'websocket.http.response.body', 'body': content})
        else:
            await send({'type': 'websocket.close', 'code': 1008})

    message = await receive()
    if message['type'] != 'websocket.connect':
        return

    async def upgrade(json_mode: bool, protocol: str | None) -> WebSocket:
        res.is_finished = True
        if ctx.is_session_active:
            app.session.store(ctx, ctx.session)
        accept: Message = {'type': 'websocket.accept', 'headers': _raw_headers(res.headers)}
        if protocol is not None:
            accept['subprotocol'] = protocol
        await send(accept)
        ws = WebSocket(receive, send, json_mode=json_mode)
        ws.protocol = protocol
        return ws

    req = _request(scope, empty_stream(), is_websocket=True)
    res = ServerResponse(sender, upgrade)
    ctx = app.new_context(req, res)
    try:
        await app.handle_request(ctx)
    # Like a client error, the connection is already closed
    except WebSocketClosed as error:
        ctx.log.debug(str(error))
    except Exception as error:
        await ctx.exception(error)

    if (ws := ctx.ws) is not None:
        await ws.close()
    elif not denied:
        await res.status(404).send()
    await ctx._finished()  # pyright: ignore[reportPrivateUsage]


async def _handle_request(app: 'App', ctx: 'Context') -> None:
    try:
        await app.handle_request(ctx)
    except Exception as error:
        if ctx.res.is_sent:
            ctx.log.exception('Exception after response has been sent')
            # Server-Sent Events would otherwise wait for events that will never be sent
            ctx.finish_sse()
        else:
            await ctx.exception(error)


async def _lifespan(app: 'App', receive: Receive, send: Send) -> None:
    while True:
        message = await receive()
        if message['type'] == 'lifespan.startup':
            try:
                await startup(app)
            except Exception as error:
                app.log.exception('Application startup failed')
                await send({'type': 'lifespan.startup.failed', 'message': str(error)})
                return
            await send({'type': 'lifespan.startup.complete'})
        elif message['type'] == 'lifespan.shutdown':
            try:
                await app.hooks.server_stop(app)
            except Exception as error:
                app.log.exception('Application shutdown failed')
                await send({'type': 'lifespan.shutdown.failed', 'message': str(error)})
                return
            await send({'type': 'lifespan.shutdown.complete'})
            return


async def reverse_proxy(app: ASGIApp, scope: Scope, receive: Receive, send: Send) -> None:
    """Use the address and protocol from the `X-Forwarded-For` and `X-Forwarded-Proto` headers."""
    if scope['type'] != 'lifespan':
        headers = Headers((name.decode('latin-1'), value.decode('latin-1')) for name, value in scope['headers'])
        scope = {**scope}
        # Only the last address has been added by the reverse proxy, all others can be chosen by the client
        if address := (headers.get('X-Forwarded-For') or '').split(',')[-1].strip():
            scope['client'] = (address, 0)
        if (headers.get('X-Forwarded-Proto') or '').lower() == 'https':
            scope['scheme'] = 'wss' if scope['type'] == 'websocket' else 'https'
    await app(scope, receive, send)


async def startup(app: 'App') -> None:
    """Start the application like the ASGI lifespan protocol does, errors are not caught."""
    setup_logging()
    app.warmup()
    await app.hooks.run_hook('app:warmup', app)
    await app.hooks.server_start(app)


def relative_path(scope: Scope) -> str:
    """Path without the root path, which ASGI servers and mounts include in the path."""
    root_path: str = scope.get('root_path', '')
    path: str = scope['path']
    return path[len(root_path) :] if root_path and path.startswith(root_path) else path


def _request(scope: Scope, body: AsyncIterator[bytes], *, is_websocket: bool) -> ServerRequest:
    root_path: str = scope.get('root_path', '')
    path = relative_path(scope) or '/'
    client = scope.get('client')
    return ServerRequest(
        method=scope.get('method', 'GET'),
        path=path,
        query_string=scope.get('query_string', b'').decode('latin-1'),
        headers=Headers((name.decode('latin-1'), value.decode('latin-1')) for name, value in scope['headers']),
        body=body,
        base_path=root_path,
        is_secure=scope.get('scheme') in ('https', 'wss'),
        is_websocket=is_websocket,
        remote_address=client[0] if client else None,
    )


def _raw_headers(headers: Headers) -> list[tuple[bytes, bytes]]:
    return [(name.lower().encode('latin-1'), value.encode('latin-1')) for name, value in headers]


def _response_start(res: ServerResponse, content: bytes | None) -> Message:
    headers = res.headers
    if content is not None and 'Content-Length' not in headers and res.status_code not in _NO_BODY_STATUS:
        headers.set('Content-Length', str(len(content)))
    return {'type': 'http.response.start', 'status': res.status_code, 'headers': _raw_headers(headers)}


class _Inbox:
    """Share the receive channel between the request body and the disconnect watcher of streaming responses.

    Request body chunks the watcher receives are kept for the body, in a temporary file once there are more than
    `BODY_BUFFER_LIMIT` bytes (like Perl's Mojo::Asset::File), so the watcher never stops receiving and always notices
    disconnects. More than `limit()` bytes are not kept, and reading the body then fails with `413`. Reading also fails
    if the client disconnects before the body is complete, so actions never mistake a partial body for a whole one.
    """

    def __init__(self, receive: Receive) -> None:
        self.disconnected = False
        self.limit: Callable[[], int | None] = lambda: None
        self._receive = receive
        self._lock = asyncio.Lock()
        self._ended = False
        self._overflowed = False
        self._kept = 0
        self._memory: deque[bytes] = deque()
        self._memory_size = 0
        self._spool: IO[bytes] | None = None
        self._spool_read = 0
        self._spool_write = 0

    async def body(self) -> AsyncIterator[bytes]:
        while (chunk := await self._next()) is not None:
            yield chunk

    def close(self) -> None:
        if self._spool is not None:
            self._spool.close()

    async def wait_disconnect(self) -> None:
        while not self.disconnected:
            async with self._lock:
                if self.disconnected:
                    return
                message = await self._receive_message()
            if message['type'] == 'http.request':
                self._keep(message)

    def _keep(self, message: Message) -> None:
        if not message.get('more_body', False):
            self._ended = True
        # Nothing after the limit is kept, so the body cannot continue with later chunks (like Perl's Mojo::Message)
        if self._overflowed or not (chunk := message.get('body', b'')):
            return
        if (limit := self.limit()) is not None and self._kept + len(chunk) > limit:
            self._overflowed = True
            return
        self._kept += len(chunk)

        # Once chunks go to the file, later ones have to follow until it is empty again, to keep the order
        if self._spool is None and self._memory_size + len(chunk) <= BODY_BUFFER_LIMIT:
            self._memory.append(chunk)
            self._memory_size += len(chunk)
            return
        if self._spool is None:
            self._spool = tempfile.TemporaryFile()  # noqa: SIM115
        # Blocking file operations, because the watcher and the body share the file position
        self._spool.seek(self._spool_write)
        self._spool.write(chunk)
        self._spool_write += len(chunk)

    async def _next(self) -> bytes | None:
        while True:
            if (chunk := self._take()) is not None:
                return chunk
            if self._overflowed:
                raise HTTPError(413, 'Maximum message size exceeded')
            if self._ended:
                return None
            if self.disconnected:
                raise HTTPError(400, 'Client disconnected before the request body was complete')
            async with self._lock:
                # The watcher might have received a message while we were waiting for the lock
                if self._memory or self._spool is not None or self._ended or self.disconnected:
                    continue
                message = await self._receive_message()
                if message['type'] == 'http.request':
                    self._ended = not message.get('more_body', False)
                    return message.get('body', b'')

    def _take(self) -> bytes | None:
        if self._memory:
            chunk = self._memory.popleft()
            self._memory_size -= len(chunk)
            return chunk
        if (spool := self._spool) is None:
            return None
        spool.seek(self._spool_read)
        if chunk := spool.read(CHUNK_SIZE):
            self._spool_read += len(chunk)
            return chunk
        spool.close()
        self._spool = None
        self._spool_read = self._spool_write = 0
        return None

    async def _receive_message(self) -> Message:
        message = await self._receive()
        if message['type'] == 'http.disconnect':
            self.disconnected = True
        return message


class Lifespan:
    """Drive the lifespan protocol of an ASGI application, like ASGI servers do.

    Used for mounted applications, and to start Mojolicious applications mounted into other frameworks. Applications
    that do not support the protocol, by returning or raising right away, or by sending anything else, are just not
    started and stopped.

    >>> mojo = Lifespan(app)
    >>> await mojo.start()
    >>> await mojo.stop()
    """

    def __init__(self, app: ASGIApp, log: logging.Logger | None = None) -> None:
        self.state: dict[str, Any] = {}
        """State the application has stored during startup.

        >>> await mojo.start()
        >>> database = mojo.state.get('database')
        """

        self._app = app
        self._log = log if log is not None else logging.getLogger('mojolicious')
        self._inbox: asyncio.Queue[Message] = asyncio.Queue()
        self._outbox: asyncio.Queue[Message] = asyncio.Queue()
        self._task: asyncio.Future[None] | None = None

    async def start(self) -> None:
        """Send the `lifespan.startup` event and wait for the application to be started.

        Raises `RuntimeError` if it failed.

        >>> await mojo.start()
        """
        # Fresh for every start, applications can be started again later, even in a different event loop (like tests)
        self.state = {}
        self._inbox, self._outbox = asyncio.Queue(), asyncio.Queue()
        scope: Scope = {'type': 'lifespan', 'asgi': {'version': '3.0', 'spec_version': '2.0'}, 'state': self.state}
        self._task = asyncio.ensure_future(self._app(scope, self._inbox.get, self._outbox.put))
        if not await self._exchange(self._task, 'startup'):
            self._task = None

    async def stop(self) -> None:
        """Send the `lifespan.shutdown` event and wait for the application to be stopped.

        Raises `RuntimeError` if it failed.

        >>> await mojo.stop()
        """
        if (task := self._task) is None:
            return
        self._task = None
        if await self._exchange(task, 'shutdown'):
            await task

    async def _exchange(self, task: asyncio.Future[None], event: str) -> bool:
        await self._inbox.put({'type': f'lifespan.{event}'})
        reply = asyncio.ensure_future(self._outbox.get())
        await asyncio.wait([reply, task], return_when=asyncio.FIRST_COMPLETED)
        if reply.done():
            message = reply.result()
        else:
            reply.cancel()
            # The application might have replied and returned right away, before the reply was received
            message = None if self._outbox.empty() else self._outbox.get_nowait()
        if message is not None and message['type'] == f'lifespan.{event}.complete':
            return True

        task.cancel()
        # Also retrieves exceptions, which are expected from applications without lifespan support
        await asyncio.gather(task, return_exceptions=True)
        if message is not None and message['type'] == f'lifespan.{event}.failed':
            raise RuntimeError(message.get('message') or f'Mounted application {event} failed')
        self._log.debug('Mounted application does not support lifespan events')
        return False


async def _drain(body: AsyncIterator[bytes], limit: int = BODY_BUFFER_LIMIT) -> None:
    drained = 0
    # The client might already be gone, the response is sent anyway
    with contextlib.suppress(HTTPError):
        async for chunk in body:
            drained += len(chunk)
            if drained > limit:
                break


async def _stream(body: AsyncIterable[bytes], send: Send, head: bool) -> None:
    if not head:
        async for chunk in body:
            await send({'type': 'http.response.body', 'body': chunk, 'more_body': True})
    await send({'type': 'http.response.body', 'body': b''})
