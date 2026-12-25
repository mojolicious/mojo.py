"""WebSockets, Server-Sent Events, and streaming responses."""

import asyncio
import itertools
from pathlib import Path

import pytest

from mojolicious import App, UserAgent, UserAgentError, WebSocketClosed
from mojolicious.sse import SSEEvent, build_event, parse_event
from mojolicious.websocket import WebSocket

from support.helpers import wait_for

HOME = Path(__file__).parent / 'support' / 'full_app'


@pytest.fixture(scope='module')
def server():
    app = App()
    app.models.events = []

    @app.get('/stream-error')
    async def stream_error(ctx):
        async def chunks():
            yield b'Hello'
            raise ValueError('Stream broke')

        await ctx.res.send(chunks())

    @app.get('/sse-forever')
    async def sse_forever(ctx):
        ctx.on_finish(lambda: app.models.events.append('sse finished'))
        await ctx.write_sse()
        try:
            for number in itertools.count():
                await ctx.write_sse(str(number))
                await asyncio.sleep(0.01)
        finally:
            app.models.events.append('sse action cancelled')

    @app.get('/sse-chunks')
    async def sse_chunks(ctx):
        async def chunks():
            # Event ends split across chunks, and an event with an encoding error that gets skipped
            for chunk in [b'data: one', b'\r\n\r', b'\ndata: \xff\n\n', b'data: t', b'wo\n', b'\nda', b'ta: three\r\r']:
                yield chunk
                await asyncio.sleep(0.01)

        await ctx.res.type('text/event-stream').send(chunks())

    @app.websocket('/close/:code')
    async def close(ctx):
        ws = await ctx.accept()
        await ws.send('bye')
        await ws.close(int(ctx.stash['code']))

    @app.websocket('/no-accept')
    async def no_accept(ctx):
        pass

    @app.websocket('/session')
    async def ws_session(ctx):
        session = ctx.session
        ws = await ctx.accept()
        await ws.send(session.get('user', 'none'))

    @app.get('/login')
    async def login(ctx):
        ctx.session['user'] = 'sri'
        await ctx.render(text='ok')

    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestWebSockets:
    def test_close_codes(self, t):
        t.websocket_ok('/close/1001').message_ok().message_is('bye').closed_ok(1001)
        t.websocket_ok('/close/4500').message_ok().message_is('bye').closed_ok(4500)

    def test_not_accepted(self, t):
        with pytest.raises(UserAgentError, match='404'):
            t.websocket_ok('/no-accept')

    def test_session(self, t):
        t.get_ok('/login').status_is(200)
        t.websocket_ok('/session').message_ok().message_is('sri').close_ok()

    def test_binary_and_close_codes(self):
        app = App()

        @app.websocket('/binary')
        async def binary(ctx):
            ws = await ctx.accept()
            assert ctx.is_established
            async for message in ws:
                await ws.send(message[::-1])

        @app.websocket('/close')
        async def close(ctx):
            ws = await ctx.accept()
            await ws.close(4001, 'Custom')

        with app.test_ua() as t:

            async def binary_messages() -> tuple[bytes, int, str]:
                async with UserAgent() as ua:
                    async with ua.websocket(t.url.replace('http', 'ws') + '/binary') as ws:
                        await ws.send(b'\x00\x01')
                        message = await ws.receive()
                    async with ua.websocket(t.url.replace('http', 'ws') + '/close') as ws:
                        async for _ in ws:
                            pass
                return message, ws.close_code or 0, ws.close_reason

            assert t.run(binary_messages()) == (b'\x01\x00', 4001, 'Custom')

    def test_websocket_connection_errors(self):
        async def connect(url: str) -> None:
            async with UserAgent() as ua, ua.websocket(url):
                pass

        with pytest.raises(UserAgentError):
            asyncio.run(connect('ws://127.0.0.1:1/'))

    def test_websocket_send_after_close(self):
        app = App()
        errors: list[int] = []

        @app.websocket('/')
        async def ws(ctx):
            ws = await ctx.accept()
            await ws.close(4000)
            try:
                await ws.send('too late')
            except WebSocketClosed as error:
                errors.append(error.code)

        with app.test_ua() as t:
            t.websocket_ok('/').closed_ok(4000)
        assert errors == [4000]

    def test_websocket_gone(self):
        async def receive() -> dict:
            return {'type': 'websocket.disconnect', 'code': 1006}

        async def send(message: dict) -> None:
            raise ConnectionResetError

        async def closed_connection() -> tuple[int | None, int]:
            ws = WebSocket(receive, send)
            await ws.close()
            await ws.close()
            with pytest.raises(WebSocketClosed) as error:
                await ws.send('too late')

            fresh = WebSocket(receive, send)
            with pytest.raises(WebSocketClosed) as fresh_error:
                await fresh.send('gone')
            return ws.close_code, error.value.code + fresh_error.value.code

        assert asyncio.run(closed_connection()) == (1006, 2012)


class TestStreaming:
    def test_stream_error_is_logged(self, t, caplog):
        with pytest.raises(UserAgentError):
            t.get_ok('/stream-error')
        assert 'Exception while streaming response' in caplog.text

    def test_sse_disconnect(self, t):
        t.get_sse_ok('/sse-forever').sse_ok().sse_text_is('0').sse_finish_ok()

        wait_for(lambda: {'sse action cancelled', 'sse finished'} <= set(t.app.models.events), 'cancelled SSE action')

    def test_sse_waits_for_slow_clients(self):
        async def run():
            ctx = App().new_mock_context()
            # Mock contexts never send the stream, like a client that stopped reading
            await ctx.write_sse()
            writer = asyncio.create_task(ctx.write_sse('hello'))
            await asyncio.sleep(0.05)
            assert not writer.done()
            await ctx._finished()
            await asyncio.wait_for(writer, 1)
            await asyncio.wait_for(ctx.write_sse('ignored'), 1)

        asyncio.run(run())

    def test_sse_chunks(self, t):
        async def events():
            async with UserAgent(base_url=t.url) as ua:
                res = await ua.get('/sse-chunks', stream=True)
                return [event.text async for event in res.sse()]

        assert t.run(events()) == ['one', 'two', 'three']

    def test_sse_encoding(self):
        data = build_event(SSEEvent(text='a\nb', type='greeting', id='1'))
        assert data == b'event: greeting\r\ndata: a\r\ndata: b\r\nid: 1\r\n\r\n'
        event, rest = parse_event(data + b'data: partial')
        assert event == SSEEvent(text='a\nb', type='greeting', id='1')
        assert rest == b'data: partial'
        assert parse_event(b': comment\n\ndata: x\n\n') == (SSEEvent(text='x'), b'')
        assert parse_event(b'event: a\nid: 1\n\nevent:\ndata\n\n') == (SSEEvent(text=''), b'')
        assert parse_event(b'event: a\nid: 1\n\n') == (None, b'')
        assert parse_event(b'data: \xff\n\ndata: ok\n\n') == (SSEEvent(text='ok'), b'')
        assert build_event(SSEEvent(comment='keep alive')) == b': keep alive\r\n\r\n'

        # Only SSE line breaks split lines
        assert build_event(SSEEvent(text='a\u2028b')) == 'data: a\u2028b\r\n\r\n'.encode()
        assert build_event(SSEEvent(text='a\r\nb\rc\n')) == b'data: a\r\ndata: b\r\ndata: c\r\n\r\n'
        assert build_event(SSEEvent(text='')) == b'data: \r\n\r\n'

        # Line breaks would inject fields
        with pytest.raises(ValueError, match='Event id cannot contain line breaks'):
            build_event(SSEEvent(text='x', id='1\ndata: injected'))
        with pytest.raises(ValueError, match='Event type cannot contain line breaks'):
            build_event(SSEEvent(text='x', type='a\rb'))
