"""Wire debugging with MOJO_SERVER_DEBUG and MOJO_CLIENT_DEBUG."""

import re

import pytest

from mojolicious import App, UserAgent
from mojolicious.debug import debug_client


@pytest.fixture
def app():
    app = App(detect_import=False)

    @app.get('/')
    async def index(ctx):
        await ctx.render(text=f'Hello {ctx.req.get("Host")}!')

    @app.post('/data')
    async def data(ctx):
        await ctx.render(data=await ctx.req.buffer())

    @app.websocket('/echo')
    async def echo(ctx):
        ws = await ctx.accept()
        async for message in ws:
            await ws.send(f'echo: {message}')

    return app


class TestDebug:
    def test_disabled(self, app, monkeypatch, capsys):
        monkeypatch.delenv('MOJO_SERVER_DEBUG', raising=False)
        monkeypatch.setenv('MOJO_CLIENT_DEBUG', '0')
        with app.test_ua() as t:
            t.get_ok('/').status_is(200)
        assert '-- ' not in capsys.readouterr().err

    def test_server(self, app, monkeypatch, capsys):
        monkeypatch.setenv('MOJO_SERVER_DEBUG', '1')
        with app.test_ua() as t:
            t.get_ok('/').status_is(200)
            err = capsys.readouterr().err
            assert re.search(r'^-- Server <<< Client \(127\.0\.0\.1:\d+\)\nGET / HTTP/1\.1\\x0d$', err, re.MULTILINE)
            assert re.search(r'^-- Server >>> Client \(127\.0\.0\.1:\d+\)\nHTTP/1\.1 200 OK\\x0d$', err, re.MULTILINE)

            # Control characters are escaped, so binary data can't break the terminal
            t.post_ok('/data', body=b'a\x00\x1b[31m\x85\xe4').status_is(200)
            assert 'a\\x00\\x1b[31m\\x85ä' in capsys.readouterr().err

            # WebSocket frames after the upgrade
            t.websocket_ok('/echo').send_ok('hi').message_ok().message_is('echo: hi').close_ok()
            err = capsys.readouterr().err
            frames = err[err.index('HTTP/1.1 101 Switching Protocols') :]
            assert '-- Server <<< Client' in frames
            assert 'echo: hi' in frames

    def test_client(self, app, monkeypatch, capsys):
        monkeypatch.setenv('MOJO_CLIENT_DEBUG', '1')
        with app.test_ua() as t:
            t.get_ok('/').status_is(200)
        err = capsys.readouterr().err
        assert re.search(r'^-- Client >>> Server \(127\.0\.0\.1:\d+\)\nGET / HTTP/1\.1\\x0d$', err, re.MULTILINE)
        assert 'User-Agent: Mojolicious (Python)\\x0d' in err
        assert re.search(r'^-- Client <<< Server \(127\.0\.0\.1:\d+\)\nHTTP/1\.1 200 OK\\x0d$', err, re.MULTILINE)

    def test_client_proxy(self, app, monkeypatch, capsys):
        monkeypatch.setenv('MOJO_CLIENT_DEBUG', '1')
        with app.test_ua() as t:
            # The test server pretends to be a proxy, requests to "localhost" bypass it
            monkeypatch.setenv('HTTP_PROXY', t.url)
            monkeypatch.setenv('NO_PROXY', 'localhost')

            async def requests() -> list[str]:
                async with UserAgent() as ua:
                    proxied = await (await ua.get('http://example.test/')).text()
                    direct = await (await ua.get(t.url.replace('127.0.0.1', 'localhost') + '/')).text()
                    return [proxied, direct]

            assert t.run(requests())[0] == 'Hello example.test!'
        err = capsys.readouterr().err
        assert re.search(r'^-- Client >>> Server \(127\.0\.0\.1:\d+\)\nGET http://example\.test/ HTTP/1\.1', err, re.M)
        assert re.search(r'^-- Client >>> Server \(localhost:\d+\)\nGET / HTTP/1\.1', err, re.MULTILINE)

    def test_unsupported_httpx2(self):
        class ChangedClient:
            def __init__(self) -> None:
                self._transport = object()

        with pytest.warns(RuntimeWarning, match='MOJO_CLIENT_DEBUG is not supported'):
            debug_client(ChangedClient())
