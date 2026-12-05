"""ASGI adapter, the only module that deals with raw ASGI messages."""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, MutableMapping
from typing import TYPE_CHECKING, Any

from mojolicious.body import empty_stream
from mojolicious.headers import Headers
from mojolicious.logger import setup_logging
from mojolicious.request import ServerRequest
from mojolicious.response import ResponseBody, ServerResponse
from mojolicious.util import status_message
from mojolicious.websocket import WebSocket

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context

type Scope = MutableMapping[str, Any]
type Message = MutableMapping[str, Any]
type Receive = Callable[[], Awaitable[Message]]
type Send = Callable[[Message], Awaitable[None]]

_NO_BODY_STATUS = frozenset([204, 304])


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
        # The server closes the connection right after responses that leave the request body unread, so read a
        # bounded amount of it first, to make sure clients get to see responses like "413" (lingering close)
        await _drain(request_body)
        if isinstance(body, AsyncIterable):
            await send(_response_start(res, None))
            stream = asyncio.create_task(_stream(body, send, scope['method'] == 'HEAD'))
            # Actions that are still running, like loops writing Server-Sent Events, get cancelled when the client
            # disconnects
            watcher = asyncio.create_task(_wait_disconnect(receive))
            watcher.add_done_callback(lambda task: task.cancelled() or handler.cancel())
            streams.append((stream, watcher))
            return
        content = body.encode() if isinstance(body, str) else (body or b'')
        await send(_response_start(res, content))
        await send({'type': 'http.response.body', 'body': b'' if scope['method'] == 'HEAD' else content})

    started = time.perf_counter()
    request_body = _body(receive)
    req = _request(scope, request_body, is_websocket=False)
    ctx = app.new_context(req, ServerResponse(sender))
    handler = asyncio.create_task(_handle_request(app, ctx))
    try:
        await asyncio.wait([handler])
    except asyncio.CancelledError:
        handler.cancel()
        raise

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
    await ctx.emit('finish')
    # Uploads are only available while the request is handled, save them to keep them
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
        # Dispatch messages to event listeners until the connection is closed
        if (ws := ctx.ws) is not None and ws.has_listeners('message'):
            await ws.listen()
    except Exception as error:
        await ctx.exception(error)

    if (ws := ctx.ws) is not None:
        await ws.close()
    elif not denied:
        await res.status(404).send()
    await ctx.emit('finish')


async def _handle_request(app: 'App', ctx: 'Context') -> None:
    try:
        await app.handle_request(ctx)
    except Exception as error:
        if ctx.res.is_sent:
            ctx.log.exception('Exception after response has been sent')
        else:
            await ctx.exception(error)


async def _lifespan(app: 'App', receive: Receive, send: Send) -> None:
    while True:
        message = await receive()
        if message['type'] == 'lifespan.startup':
            try:
                setup_logging()
                app.warmup()
                await app.hooks.run_hook('app:warmup', app)
                await app.hooks.server_start(app)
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


def _request(scope: Scope, body: AsyncIterator[bytes], *, is_websocket: bool) -> ServerRequest:
    root_path: str = scope.get('root_path', '')
    path: str = scope['path']
    if root_path and path.startswith(root_path):
        path = path[len(root_path) :] or '/'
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


def _raw_headers(headers: Headers, exclude: set[str] | None = None) -> list[tuple[bytes, bytes]]:
    return [
        (name.lower().encode('latin-1'), value.encode('latin-1'))
        for name, value in headers
        if exclude is None or name.lower() not in exclude
    ]


def _response_start(res: ServerResponse, content: bytes | None) -> Message:
    headers = res.headers
    if content is not None and 'Content-Length' not in headers and res.status_code not in _NO_BODY_STATUS:
        headers.set('Content-Length', str(len(content)))
    return {'type': 'http.response.start', 'status': res.status_code, 'headers': _raw_headers(headers)}


async def _body(receive: Receive) -> AsyncIterator[bytes]:
    while True:
        message = await receive()
        if message['type'] != 'http.request':
            return
        yield message.get('body', b'')
        if not message.get('more_body', False):
            return


async def _drain(body: AsyncIterator[bytes], limit: int = 1024 * 1024) -> None:
    drained = 0
    async for chunk in body:
        drained += len(chunk)
        if drained > limit:
            break


async def _stream(body: AsyncIterable[bytes], send: Send, head: bool) -> None:
    if not head:
        async for chunk in body:
            await send({'type': 'http.response.body', 'body': chunk, 'more_body': True})
    await send({'type': 'http.response.body', 'body': b''})


async def _wait_disconnect(receive: Receive) -> None:
    while (await receive())['type'] != 'http.disconnect':
        pass
