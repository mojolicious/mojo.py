"""ASGI adapter."""

import asyncio
import gzip
from collections.abc import MutableMapping
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from mojolicious import App, HTTPError
from mojolicious.asgi import BODY_BUFFER_LIMIT, Lifespan, _Inbox
from mojolicious.plugins import mount

HOME = Path(__file__).parent / 'support' / 'full_app'


def asgi(app: App, scope: dict[str, Any], messages: list[dict[str, Any]]) -> list[MutableMapping[str, Any]]:
    """Call the application directly with ASGI messages and return everything it sent."""
    sent: list[MutableMapping[str, Any]] = []
    queue = list(messages)

    async def receive() -> dict[str, Any]:
        if queue:
            return queue.pop(0)
        await asyncio.sleep(3600)
        return {}

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


def http_scope(path: str, **extra: Any) -> dict[str, Any]:
    return {'type': 'http', 'method': 'GET', 'path': path, 'query_string': b'', 'headers': [], **extra}


class TestASGI:
    def test_inbox(self):
        """The disconnect watcher keeps receiving, request body chunks over the limit are kept in a temporary file."""
        chunk = b'x' * (BODY_BUFFER_LIMIT // 2 + 1)
        messages: list[dict[str, Any]] = [
            *[{'type': 'http.request', 'body': bytes([n]) * len(chunk), 'more_body': True} for n in range(3)],
            {'type': 'http.request', 'body': b'end', 'more_body': False},
            {'type': 'http.disconnect'},
        ]

        async def receive() -> dict[str, Any]:
            await asyncio.sleep(0)
            return messages.pop(0)

        async def run():
            inbox = _Inbox(receive)
            await inbox.wait_disconnect()
            spooled = inbox._spool is not None
            body = b''.join([part async for part in inbox.body()])
            again = [part async for part in inbox.body()]
            return spooled, body, inbox.disconnected, again

        spooled, body, disconnected, again = asyncio.run(run())
        assert spooled is True
        assert body == b''.join(bytes([n]) * len(chunk) for n in range(3)) + b'end'
        assert disconnected is True
        assert again == []

    def test_inbox_limit(self):
        messages: list[dict[str, Any]] = [
            {'type': 'http.request', 'body': b'abc', 'more_body': True},
            {'type': 'http.request', 'body': b'defgh', 'more_body': True},
            # Would still fit, but must not be kept after the chunk that was dropped
            {'type': 'http.request', 'body': b'i', 'more_body': False},
            {'type': 'http.disconnect'},
        ]

        async def receive() -> dict[str, Any]:
            return messages.pop(0)

        async def run():
            inbox = _Inbox(receive)
            inbox.limit = lambda: 5
            await inbox.wait_disconnect()
            parts: list[bytes] = []
            with pytest.raises(HTTPError, match='Maximum message size exceeded'):
                async for part in inbox.body():
                    parts.append(part)
            return parts

        assert asyncio.run(run()) == [b'abc']

    def test_inbox_disconnect(self):
        """A body that is cut off by a disconnect is not mistaken for a complete one."""
        messages: list[dict[str, Any]] = [
            {'type': 'http.request', 'body': b'abc', 'more_body': True},
            {'type': 'http.disconnect'},
        ]

        async def receive() -> dict[str, Any]:
            return messages.pop(0)

        async def run():
            parts: list[bytes] = []
            with pytest.raises(HTTPError, match='Client disconnected'):
                async for part in _Inbox(receive).body():
                    parts.append(part)
            return parts

        assert asyncio.run(run()) == [b'abc']

    def test_truncated_body(self):
        app = App()
        saved: list[int] = []

        @app.put('/upload')
        async def upload(ctx):
            saved.append(len(await ctx.req.buffer()))
            await ctx.render(text='saved')

        scope = http_scope('/upload', method='PUT', headers=[(b'content-length', b'1000')])
        sent = asgi(
            app, scope, [{'type': 'http.request', 'body': b'x' * 100, 'more_body': True}, {'type': 'http.disconnect'}]
        )
        assert saved == []
        assert sent[0]['status'] == 400

    def test_streaming_with_unread_body(self):
        """Streaming responses notice disconnects even when a large request body has not been read."""
        app = App()
        events: list[int] = []

        @app.post('/events')
        async def stream(ctx):
            for n in range(100):
                await ctx.write_sse(str(n))
                events.append(n)
                await asyncio.sleep(0.01)

        async def run():
            messages = [{'type': 'http.request', 'body': b'x' * 65536, 'more_body': True} for _ in range(40)]
            disconnect = asyncio.Event()

            async def receive() -> dict[str, Any]:
                if messages:
                    return messages.pop(0)
                await disconnect.wait()
                return {'type': 'http.disconnect'}

            async def send(message: MutableMapping[str, Any]) -> None:
                pass

            task = asyncio.create_task(app(http_scope('/events', method='POST'), receive, send))
            await asyncio.sleep(0.05)
            disconnect.set()
            await asyncio.wait_for(task, 1)

        asyncio.run(run())
        assert 0 < len(events) < 20

    def test_unsupported_scope(self):
        with pytest.raises(ValueError, match='Unsupported ASGI scope type "foo"'):
            asgi(App(), {'type': 'foo'}, [])

    def test_root_path(self):
        app = App()

        @app.get('/foo')
        async def foo(ctx):
            await ctx.render(text=f'{ctx.req.path} {ctx.url_for("foo")} {ctx.req.url}')

        sent = asgi(app, http_scope('/app/foo', root_path='/app', query_string=b'a=b'), [{'type': 'http.request'}])
        assert sent[1]['body'] == b'/foo /app/foo /app/foo?a=b'

    def test_root_path_with_mount(self):
        blog = App()

        @blog.get('/post/:id').name('post')
        async def post(ctx):
            await ctx.render(text=f'{ctx.req.path} {ctx.url_for("post", id=2)}')

        app = App()
        app.plugin(mount, app=blog, path='/blog')
        sent = asgi(app, http_scope('/app/blog/post/1', root_path='/app'), [{'type': 'http.request'}])
        assert sent[1]['body'] == b'/post/1 /app/blog/post/2'

    def test_escaped_root_path(self):
        app = App()

        @app.get('/foo')
        async def foo(ctx):
            await ctx.render(text=f'{ctx.url_for("foo")} {ctx.url_for("/b?c=d")}')

        sent = asgi(app, http_scope('/a b/foo', root_path='/a b'), [{'type': 'http.request'}])
        assert sent[1]['body'] == b'/a%20b/foo /a%20b/b?c=d'

    @pytest.mark.parametrize('path', ['/foo/../admin', '/foo/..', '/./foo', '/blog/../admin'])
    def test_dot_segments(self, path):
        seen: list[str] = []
        blog, app = App(mode='production'), App(mode='production')
        for current in (blog, app):
            current.any('/*path', lambda ctx: ctx.render(text='Reached'))
            current.hook('dispatch:before')(lambda ctx: seen.append(ctx.req.path))
        app.plugin(mount, app=blog, path='/blog')

        sent = asgi(app, http_scope(path), [{'type': 'http.request'}])
        assert sent[0]['status'] == 400
        extensions = {'websocket.http.response': {}}
        scope = http_scope(path, type='websocket', extensions=extensions)
        assert asgi(app, scope, [{'type': 'websocket.connect'}])[0]['status'] == 400
        assert seen == []

        sent = asgi(app, http_scope('/foo/.../.bar..'), [{'type': 'http.request'}])
        assert sent[1]['body'] == b'Reached'

    def test_exception_after_response(self, caplog):
        app = App()

        @app.get('/')
        async def index(ctx):
            await ctx.render(text='Sent')
            raise ValueError('Too late')

        sent = asgi(app, http_scope('/'), [{'type': 'http.request'}])
        assert sent[1]['body'] == b'Sent'
        assert 'Exception after response has been sent' in caplog.text

    def test_exception_after_sse(self, caplog):
        """Server-Sent Events responses end when the action fails, instead of waiting for the client to disconnect."""
        app = App()

        @app.get('/events')
        async def events(ctx):
            await ctx.write_sse('one')
            raise ValueError('Too late')

        async def receive() -> dict[str, Any]:
            await asyncio.sleep(3600)
            return {}

        sent: list[MutableMapping[str, Any]] = []

        async def send(message: MutableMapping[str, Any]) -> None:
            sent.append(message)

        asyncio.run(asyncio.wait_for(app(http_scope('/events'), receive, send), 5))
        assert sent[1]['body'] == b'data: one\r\n\r\n'
        assert sent[-1] == {'type': 'http.response.body', 'body': b''}
        assert 'Exception after response has been sent' in caplog.text

    def test_on_finish(self):
        """Finish callbacks can be sync or async, and are called in registration order after the response."""
        app = App()
        events: list[str] = []

        @app.get('/')
        async def index(ctx):
            ctx.on_finish(lambda: events.append('sync'))

            @ctx.on_finish
            async def cleanup():
                events.append('async')

            await ctx.render(text='Hello')
            events.append('rendered')

        sent = asgi(app, http_scope('/'), [{'type': 'http.request'}])
        assert sent[-1]['body'] == b'Hello'
        assert events == ['rendered', 'sync', 'async']

    def test_on_finish_exception(self, caplog):
        """A failing finish callback is logged, and the callbacks after it still get called."""
        app = App()
        events: list[str] = []

        @app.get('/')
        async def index(ctx):
            ctx.on_finish(lambda: 1 / 0)
            ctx.on_finish(lambda: events.append('released'))
            await ctx.render(text='Hello')

        sent = asgi(app, http_scope('/'), [{'type': 'http.request'}])
        assert sent[-1]['body'] == b'Hello'
        assert events == ['released']
        assert 'Exception in finish callback' in caplog.text

    def test_head_with_sse(self):
        """Responses to HEAD requests are complete after the headers, actions waiting to send events get cancelled."""
        app = App()
        events: list[str] = []

        @app.get('/events')
        async def sse(ctx):
            ctx.on_finish(lambda: events.append('finished'))
            try:
                while True:
                    await ctx.write_sse('event')
            finally:
                events.append('cancelled')

        sent = asgi(app, http_scope('/events', method='HEAD'), [{'type': 'http.request'}])
        assert sent[0]['status'] == 200
        assert sent[1] == {'type': 'http.response.body', 'body': b''}
        assert events == ['cancelled', 'finished']

    def test_exception_in_exception_page(self, caplog):
        app = App(mode='production')

        @app.get('/')
        async def index(ctx):
            raise ValueError('Original')

        @app.helper
        async def html_exception(ctx, error):
            raise RuntimeError('Broken exception page')

        assert asgi(app, http_scope('/'), [{'type': 'http.request'}]) == []
        assert 'Exception while rendering exception' in caplog.text
        assert 'Broken exception page' in caplog.text

    def test_session_store_exception(self, caplog):
        """Sessions that cannot be stored result in a normal exception page, without the headers of the failed body."""
        app = App(exception_format='txt', mode='production')

        @app.get('/')
        async def index(ctx):
            ctx.session['when'] = datetime.now()
            await ctx.res.set('Content-Encoding', 'gzip').length(23).send(gzip.compress(b'Never sent'))

        sent = asgi(app, http_scope('/'), [{'type': 'http.request'}])
        assert len(sent) == 2
        assert sent[0]['status'] == 500
        assert sent[0]['headers'] == [(b'content-type', b'text/plain; charset=utf-8'), (b'content-length', b'21')]
        assert sent[1]['body'] == b'Internal Server Error'
        assert 'Server error' in caplog.text
        assert 'not JSON serializable' in caplog.text
        assert 'Exception after response has been sent' not in caplog.text

    def test_send_hook_exception(self):
        app = App(exception_format='txt')

        @app.hook('send:before')
        async def before(ctx, body):
            if ctx.req.path == '/broken':
                raise ValueError('Broken hook')
            if ctx.req.path == '/replaced':
                await ctx.res.status(201).send('Replaced')

        app.get('/broken').to(lambda ctx: ctx.render(text='Broken'))
        app.get('/replaced').to(lambda ctx: ctx.render(text='Original'))

        sent = asgi(app, http_scope('/broken'), [{'type': 'http.request'}])
        assert len(sent) == 2
        assert sent[0]['status'] == 500
        assert b'ValueError: Broken hook' in sent[1]['body']

        # Responses sent by the hook itself replace the original one
        sent = asgi(app, http_scope('/replaced'), [{'type': 'http.request'}])
        assert len(sent) == 2
        assert sent[0]['status'] == 201
        assert sent[1]['body'] == b'Replaced'

    def test_websocket_session_store_exception(self, caplog):
        app = App()

        @app.websocket('/ws')
        async def ws(ctx):
            ctx.session['when'] = datetime.now()
            await ctx.accept()

        scope = {'type': 'websocket', 'path': '/ws', 'query_string': b'', 'headers': [],
                 'extensions': {'websocket.http.response': {}}}  # fmt: skip
        sent = asgi(app, scope, [{'type': 'websocket.connect'}])
        assert [m['type'] for m in sent] == ['websocket.http.response.start', 'websocket.http.response.body']
        assert sent[0]['status'] == 500
        assert 'not JSON serializable' in caplog.text

    def test_websocket_denied_without_extension(self):
        app = App()

        @app.websocket('/ws')
        async def ws(ctx):
            await ctx.render(text='Go away', status=403)

        scope = {'type': 'websocket', 'path': '/ws', 'query_string': b'', 'headers': []}
        assert asgi(app, scope, [{'type': 'websocket.connect'}]) == [{'type': 'websocket.close', 'code': 1008}]
        assert asgi(app, scope, [{'type': 'websocket.disconnect'}]) == []

    def test_websocket_handshake_exception(self, caplog):
        app = App()

        @app.websocket('/ws')
        async def ws(ctx):
            raise ValueError('Handshake failed')

        scope = {'type': 'websocket', 'path': '/ws', 'query_string': b'', 'headers': [],
                 'extensions': {'websocket.http.response': {}}}  # fmt: skip
        sent = asgi(app, scope, [{'type': 'websocket.connect'}])
        assert sent[0]['type'] == 'websocket.http.response.start'
        assert sent[0]['status'] == 500
        assert 'WebSocket error' in caplog.text

    def test_lifespan_failures(self, caplog):
        app = App()

        @app.on_start
        async def start(app):
            raise RuntimeError('Startup failed')

        sent = asgi(app, {'type': 'lifespan'}, [{'type': 'lifespan.startup'}])
        assert sent == [{'type': 'lifespan.startup.failed', 'message': 'Startup failed'}]

        app = App()

        @app.on_stop
        async def stop(app):
            raise RuntimeError('Shutdown failed')

        sent = asgi(app, {'type': 'lifespan'}, [{'type': 'lifespan.startup'}, {'type': 'lifespan.shutdown'}])
        assert sent == [
            {'type': 'lifespan.startup.complete'},
            {'type': 'lifespan.shutdown.failed', 'message': 'Shutdown failed'},
        ]
        assert 'Application shutdown failed' in caplog.text

    def test_lifespan_driver(self):
        app = App()
        events = []
        app.on_start(lambda app: events.append('start'))
        app.on_stop(lambda app: events.append('stop'))

        async def run():
            mojo = Lifespan(app)
            await mojo.start()
            events.append('running')
            await mojo.stop()

        asyncio.run(run())
        assert events == ['start', 'running', 'stop']


def header_middleware(asgi_app, *, name):
    async def middleware(scope, receive, send):
        async def send_with_header(message):
            if message['type'] == 'http.response.start':
                message['headers'] = [*message['headers'], (b'x-order', name.encode())]
            await send(message)

        await asgi_app(scope, receive, send_with_header)

    return middleware


class TestMiddleware:
    def test_order_and_mounts(self):
        blog = App()
        blog.get('/').to(lambda ctx: ctx.render(text='Blog'))

        app = App()
        app.get('/').to(lambda ctx: ctx.render(text='Main'))
        app.plugin(mount, app=blog, path='/blog')
        app.middleware(header_middleware, name='outer')
        app.middleware(header_middleware, name='inner')

        with app.test_ua() as t:
            # The inner middleware sees the response first, so the outer one appends its header last
            t.get_ok('/').status_is(200).body_is('Main').header_is('X-Order', 'inner, outer')
            t.get_ok('/blog').status_is(200).body_is('Blog').header_is('X-Order', 'inner, outer')

        # Added later, the middleware chain is rebuilt
        app.middleware(header_middleware, name='last')
        sent = asgi(app, http_scope('/'), [{'type': 'http.request'}])
        assert [value for name, value in sent[0]['headers'] if name == b'x-order'] == [b'last', b'inner', b'outer']

    def test_reverse_proxy(self, monkeypatch):
        monkeypatch.setenv('MOJO_REVERSE_PROXY', '1')
        addresses = []

        def address_middleware(asgi_app):
            async def middleware(scope, receive, send):
                addresses.append(scope['client'][0])
                await asgi_app(scope, receive, send)

            return middleware

        app = App()

        @app.websocket('/ws')
        async def ws(ctx):
            addresses.append(ctx.req.ip)
            addresses.append(ctx.req.protocol)

        app.middleware(address_middleware)
        headers = [(b'x-forwarded-for', b'6.6.6.6'), (b'x-forwarded-for', b'1.2.3.4'), (b'x-forwarded-proto', b'https')]
        scope = {'type': 'websocket', 'path': '/ws', 'query_string': b'', 'headers': headers,
                 'client': ('127.0.0.1', 1234)}  # fmt: skip
        asgi(app, scope, [{'type': 'websocket.connect'}])
        assert addresses == ['1.2.3.4', '1.2.3.4', 'https']

    def test_lifespan(self):
        app = App()
        events = []
        app.on_start(lambda app: events.append('start'))
        app.on_stop(lambda app: events.append('stop'))
        app.middleware(header_middleware, name='test')
        sent = asgi(app, {'type': 'lifespan'}, [{'type': 'lifespan.startup'}, {'type': 'lifespan.shutdown'}])
        assert sent == [{'type': 'lifespan.startup.complete'}, {'type': 'lifespan.shutdown.complete'}]
        assert events == ['start', 'stop']
