"""ASGI adapter."""

import asyncio
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import pytest

from mojolicious import (
    App,
)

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

    def test_exception_after_response(self, caplog):
        app = App()

        @app.get('/')
        async def index(ctx):
            await ctx.render(text='Sent')
            raise ValueError('Too late')

        sent = asgi(app, http_scope('/'), [{'type': 'http.request'}])
        assert sent[1]['body'] == b'Sent'
        assert 'Exception after response has been sent' in caplog.text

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
