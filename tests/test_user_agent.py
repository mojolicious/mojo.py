"""User agent and test user agent."""

import asyncio
import inspect
import json
import os
from pathlib import Path
from typing import Any

import pytest

from mojolicious import App, Params, UserAgent, UserAgentError
from mojolicious.user_agent import RequestKwargs, WebSocketKwargs
from mojolicious.user_agent.response import UserAgentResponse

HOME = Path(__file__).parent / 'support' / 'full_app'


@pytest.fixture(scope='module')
def server():
    app = App()

    @app.post('/echo')
    async def echo(ctx):
        await ctx.render(data=await ctx.req.buffer(), format='txt')

    @app.get('/redirect/:code/:count', code=r'\d+', count=r'\d+')
    async def redirects(ctx):
        code, count = int(ctx.stash['code']), int(ctx.stash['count'])
        if count == 0:
            body = await ctx.req.text()
            names = ('Authorization', 'Content-Type', 'Proxy-Authorization', 'X-Custom')
            headers = {name: ctx.req.get(name) for name in names}
            return await ctx.render(json={'method': ctx.req.method, 'body': body, 'headers': headers})
        await ctx.redirect_to('redirects', status=code, code=code, count=count - 1)

    @app.get('/invalid-redirect')
    async def invalid_redirect(ctx):
        await ctx.res.status(302).set('Location', 'http://[::1/').send('Invalid')

    app.any(['POST', 'PUT'], '/redirect/:code/:count', code=r'\d+', count=r'\d+').to(redirects)

    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestUserAgent:
    def test_invalid_urls(self, t):
        async def request():
            async with UserAgent(base_url=t.url, max_redirects=5) as ua:
                with pytest.raises(UserAgentError, match='Invalid port'):
                    await ua.get('/invalid-redirect')
                pool = ua._client._transport._pool  # pyright: ignore[reportAttributeAccessIssue]
                assert not [connection for connection in pool.connections if not connection.is_idle()]
                with pytest.raises(UserAgentError, match='Invalid non-printable ASCII character'):
                    await ua.get('http://a\x00b/')
                with pytest.raises(UserAgentError, match='Invalid non-printable ASCII character'):
                    async with ua.websocket('ws://a\x00b/'):
                        pass

        t.run(request())

    def test_redirects(self, t, tmp_path, monkeypatch):
        async def follow(method, status, **options):
            async with UserAgent(base_url=t.url, max_redirects=5) as ua:
                ua.add_hook('request', lambda ua, options: options.headers.update({'X-Custom': 'yes'}))
                ua.add_hook('request', lambda ua, options: options.headers.update({'Proxy-Authorization': 'a'}))
                res = await ua.request(method, f'/redirect/{status}/2', auth='user:pass', **options)
                return res.status, await res.json()

        status, data = t.run(follow('POST', 302, body=b'data', headers={'Content-Type': 'text/plain'}))
        assert status == 200
        headers = {'Authorization': None, 'Content-Type': None, 'Proxy-Authorization': None, 'X-Custom': 'yes'}
        assert data == {'method': 'GET', 'body': '', 'headers': headers}
        status, data = t.run(follow('PUT', 301, body=b'data'))
        assert data['method'] == 'GET'
        assert data['body'] == ''
        status, data = t.run(follow('POST', 307, body=b'data', headers={'Content-Type': 'text/plain'}))
        headers['Content-Type'] = 'text/plain'
        assert data == {'method': 'POST', 'body': 'data', 'headers': headers}
        status, data = t.run(follow('PUT', 308, body=b'data'))
        assert (data['method'], data['body']) == ('PUT', 'data')

        # Multipart bodies are sent again, streamed ones cannot be
        status, data = t.run(follow('POST', 307, files={'file': ('a.txt', b'uploaded')}))
        assert (status, data['method']) == (200, 'POST')
        assert 'uploaded' in data['body']

        # Files are streamed from disk, and sent again for redirects
        upload = tmp_path / 'b.txt'
        upload.write_bytes(b'from disk')
        handles: list[Any] = []
        path_open = Path.open
        monkeypatch.setattr(Path, 'open', lambda self, *args: handles.append(path_open(self, *args)) or handles[-1])
        status, data = t.run(follow('POST', 307, files={'file': upload}))
        assert (status, data['method']) == (200, 'POST')
        assert 'filename="b.txt"' in data['body']
        assert 'from disk' in data['body']
        assert len(handles) == 1
        assert handles[0].closed
        monkeypatch.undo()

        async def stream():
            yield b'data'

        async def streamed():
            async with UserAgent(base_url=t.url, max_redirects=5) as ua:
                return (await ua.post('/redirect/307/2', body=stream())).status

        assert t.run(streamed()) == 307

    def test_redirect_limit(self, t):
        async def follow():
            async with UserAgent(base_url=t.url, max_redirects=2) as ua:
                res = await ua.get('/redirect/302/5')
                return res.status, res.get('Location')

        status, location = t.run(follow())
        assert status == 302
        assert location is not None and location.endswith('/redirect/302/2')

    def test_streaming_body(self, t):
        async def chunks():
            yield b'Hello '
            yield b'World'

        async def upload():
            async with UserAgent(base_url=t.url) as ua:
                return await (await ua.post('/echo', body=chunks())).text()

        assert t.run(upload()) == 'Hello World'

    def test_spooled_response(self, t, tmp_path):
        data = os.urandom(2 * 1024 * 1024 + 1)

        async def request() -> tuple[bool, bytes, bytes, bytes]:
            async with UserAgent(base_url=t.url) as ua:
                res = await ua.post('/echo', body=data)
                # Large responses are kept in a temporary file until they are needed
                rolled = res._spool._rolled  # pyright: ignore[reportAttributeAccessIssue]
                await res.save(tmp_path / 'response.bin')
                chunks = b''.join([chunk async for chunk in res])
                buffered = await res.buffer()
                await res.close()
                return rolled, chunks, buffered, (tmp_path / 'response.bin').read_bytes()

        rolled, chunks, buffered, saved = t.run(request())
        assert rolled is True
        assert chunks == data
        assert buffered == data
        assert saved == data

    def test_save_streaming_body(self, t, tmp_path):
        async def request() -> bytes:
            async with UserAgent(base_url=t.url) as ua:
                res = await ua.post('/echo', body=b'Hello World', stream=True)
                await res.save(tmp_path / 'response.txt')
                return (tmp_path / 'response.txt').read_bytes()

        assert t.run(request()) == b'Hello World'

    def test_invalid_response_body(self, t):
        async def request() -> None:
            async with UserAgent(base_url=t.url) as ua:
                res = await ua.post('/echo', body=b'{bad')
                await res.json()

        with pytest.raises(UserAgentError, match='Invalid JSON in response'):
            t.run(request())

    def test_connection_error(self):
        async def request():
            async with UserAgent(timeout=1) as ua:
                await ua.get('http://127.0.0.1:1/')

        with pytest.raises(UserAgentError):
            asyncio.run(request())

    def test_request_options(self):
        app = App()

        @app.any('/echo')
        async def echo(ctx):
            params = await ctx.params()
            await ctx.render(
                json={
                    'body': await ctx.req.text(),
                    'type': ctx.req.get('Content-Type'),
                    'auth': ctx.req.userinfo,
                    'query': params.get_all('q'),
                    'query_string': ctx.req.query_string,
                }
            )

        with app.test_ua() as t:

            async def requests() -> list[Any]:
                async with UserAgent(base_url=t.url) as ua:
                    yaml = await (await ua.post('/echo', yaml={'a': 1}, auth='sri:pass')).json()
                    form = await (await ua.post('/echo', form=Params('q=1&q=2'))).json()
                    query = await (await ua.get('/echo', query=Params('q=x&q=y'))).json()
                    lists = await (await ua.get('/echo', query={'q': ['x', 'y'], 'n': None, 'i': 3})).json()
                    res = await ua.get('/echo', query={'q': 3})
                    return [yaml, form['query'], query['query'], lists['query_string'], repr(res), res.type]

            yaml, form, query, lists, res, content_type = t.run(requests())
            assert yaml == {'body': 'a: 1\n', 'type': 'text/yaml', 'auth': 'sri:pass', 'query': [], 'query_string': ''}
            assert form == ['1', '2']
            assert query == ['x', 'y']
            assert lists == 'q=x&q=y&i=3'
            assert res == '<UserAgentResponse [200]>'
            assert content_type == 'application/json; charset=utf-8'

    def test_cookies(self):
        app = App()

        @app.get('/login')
        async def login(ctx):
            await ctx.res.set_cookie('sid', 'sri', path='/').send('ok')

        @app.get('/whoami')
        async def whoami(ctx):
            await ctx.render(text=ctx.req.cookies.get('sid', 'anonymous'))

        with app.test_ua() as t:

            async def login_and_check(cookies: bool) -> str:
                async with UserAgent(base_url=t.url, cookies=cookies) as ua:
                    await ua.get('/login')
                    return await (await ua.get('/whoami')).text()

            assert t.run(login_and_check(True)) == 'sri'
            assert t.run(login_and_check(False)) == 'anonymous'

    def test_with_jar(self):
        app = App()

        @app.get('/login/:name')
        async def login(ctx):
            ctx.res.set_cookie('sid', ctx.stash['name'], path='/')
            await ctx.redirect_to('whoami')

        @app.get('/whoami')
        async def whoami(ctx):
            await ctx.render(text=ctx.req.cookies.get('sid', 'anonymous'))

        @app.websocket('/ws/:name')
        async def ws(ctx):
            ctx.res.set_cookie('sid', ctx.stash['name'], path='/')
            ws = await ctx.accept()
            await ws.send(ctx.req.cookies.get('sid', 'anonymous'))

        with app.test_ua() as t:

            async def cookies() -> None:
                async with UserAgent(base_url=t.url, max_redirects=1) as ua:

                    async def get(url: str, **options: Any) -> str:
                        return await (await ua.get(url, **options)).text()

                    async def connect(name: str, **options: Any) -> str | bytes | None:
                        async with ua.websocket(f'/ws/{name}', **options) as ws:
                            return await ws.receive()

                    # Nothing is stored, not even for redirects
                    assert await get('/login/sri', with_jar=False) == 'anonymous'
                    assert await connect('sri', with_jar=False) == 'anonymous'
                    assert await get('/whoami') == 'anonymous'

                    # Nothing is sent or replaced
                    assert await get('/login/sri') == 'sri'
                    assert await get('/whoami', with_jar=False) == 'anonymous'
                    assert await get('/whoami', with_jar=False, headers={'Cookie': 'sid=custom'}) == 'custom'
                    assert await get('/login/marcus', with_jar=False) == 'anonymous'
                    assert await connect('marcus', with_jar=False) == 'anonymous'
                    assert await connect('joel') == 'sri'
                    assert await get('/whoami') == 'joel'

                    # Concurrent requests do not affect each other
                    results = await asyncio.gather(*(get('/whoami', with_jar=i % 2 == 0) for i in range(4)))
                    assert results == ['joel', 'anonymous', 'joel', 'anonymous']

                    ua.add_hook('request', lambda ua, options: setattr(options, 'with_jar', False))
                    assert await get('/whoami') == 'anonymous'

            t.run(cookies())

    def test_custom_headers(self):
        app = App()

        @app.any('/headers')
        async def headers(ctx):
            names = ['Authorization', 'Content-Type', 'User-Agent']
            await ctx.render(json=[ctx.req.headers.get_all(name) for name in names])

        @app.post('/upload')
        async def upload(ctx):
            upload = await ctx.req.upload('file')
            await ctx.render(text=(await upload.read()).decode())

        @app.websocket('/ws')
        async def ws(ctx):
            ws = await ctx.accept()
            await ws.send(' '.join(ctx.req.headers.get_all('User-Agent')))

        with app.test_ua() as t:

            async def requests() -> list[Any]:
                async with UserAgent(base_url=t.url) as ua:
                    custom = {'authorization': 'Bearer test', 'content-type': 'text/test', 'user-agent': 'Test'}
                    res = await ua.post('/headers', headers=custom, json={}, auth='sri:pass')
                    file = await ua.post(
                        '/upload', headers={'content-type': 'multipart/form-data'}, files={'file': ('a.txt', b'Works')}
                    )
                    async with ua.websocket('/ws', headers={'user-agent': 'Test'}) as ws:
                        return [await res.json(), await file.text(), await ws.receive()]

            assert t.run(requests()) == [[['Bearer test'], ['text/test'], ['Test']], 'Works', 'Test']

    def test_method_shortcuts(self):
        app = App()

        @app.any('/method')
        async def method(ctx):
            await ctx.res.set('X-Method', ctx.req.method).send(ctx.req.method)

        with app.test_ua() as t:

            async def requests() -> list[str | None]:
                async with UserAgent(base_url=t.url) as ua:
                    methods = [ua.delete, ua.get, ua.head, ua.options, ua.patch, ua.post, ua.put, ua.query]
                    return [(await method('/method')).get('X-Method') for method in methods]

            assert t.run(requests()) == ['DELETE', 'GET', 'HEAD', 'OPTIONS', 'PATCH', 'POST', 'PUT', 'QUERY']

    def test_max_response_size(self, monkeypatch):
        closed: list[bool] = []
        close = UserAgentResponse.close

        async def tracking_close(self):
            closed.append(True)
            await close(self)

        monkeypatch.setattr(UserAgentResponse, 'close', tracking_close)
        app = App()

        @app.get('/')
        async def index(ctx):
            await ctx.render(text='x' * 100)

        with app.test_ua() as t:

            async def request(size: int) -> int:
                async with UserAgent(base_url=t.url, max_response_size=size) as ua:
                    return len(await (await ua.get('/')).buffer())

            assert t.run(request(100)) == 100
            assert closed == []
            with pytest.raises(UserAgentError, match='Maximum response size exceeded'):
                t.run(request(99))
            assert closed == [True]

            # Responses to HEAD requests have the "Content-Length" of the full body, but no body
            async def head(size: int) -> str | None:
                async with UserAgent(base_url=t.url, max_response_size=size) as ua:
                    return (await ua.head('/')).get('Content-Length')

            assert t.run(head(99)) == '100'


class TestTestUserAgent:
    def test_errors_and_assertions(self):
        app = App()

        @app.get('/')
        async def index(ctx):
            await ctx.res.set('X-Test', 'yes').type('text/plain').send('Hello')

        with app.test_ua() as t:
            with pytest.raises(AssertionError, match='No response yet'):
                t.status_is(200)
            with pytest.raises(AssertionError, match='No WebSocket connection yet'):
                t.send_ok('x')
            assert isinstance(t.ua, UserAgent)
            t.get_ok('/').header_exists('X-Test').header_isnt('X-Test', 'no').type_like(r'^text/')
            t.body_isnt('Bye').body_unlike('Bye').element_exists_not('p').text_unlike('p', 'x')
            with pytest.raises(AssertionError):
                t.status_is(404)

    def test_more_assertions(self):
        app = App()

        @app.get('/')
        async def index(ctx):
            await ctx.render(inline='<p class="a">One</p><p class="b">Two</p><a href="/x">X</a>')

        @app.get('/json')
        async def json_data(ctx):
            ctx.session['user'] = 'sri'
            await ctx.render(json={'name': 'Mojolicious', 'list': [1, 2]})

        @app.websocket('/ws')
        async def ws(ctx):
            ws = await ctx.accept()
            async for message in ws:
                await ws.send(json.dumps({'echo': message}))

        @app.websocket('/ws/query')
        async def ws_query(ctx):
            await (await ctx.accept()).send(ctx.req.query_string)

        @app.get('/user')
        async def user(ctx):
            await ctx.render(text=ctx.session.get('user', 'none'))

        with app.test_ua() as t:
            t.get_ok('/').status_isnt(404).type_isnt('text/plain').type_unlike(r'json').header_unlike('X-Foo', 'x')
            t.element_count_is('p', 2).element_count_is('div', 0).text_isnt('p', 'Two')
            t.attr_isnt('a', 'href', '/y').attr_like('a', 'href', r'^/').attr_unlike('a', 'href', r'y')
            t.get_ok('/json').json_hasnt('/missing').json_like(r'Mojo', '/name').json_unlike(r'^\d+$', '/name')
            t.get_ok('/user').body_is('sri')
            t.reset_session().get_ok('/user').body_is('none')
            t.websocket_ok('/ws').send_ok('hi').message_ok().message_isnt('ho').message_unlike(r'^ho')
            t.json_message_is('hi', '/echo').json_message_has('/echo').json_message_hasnt('/missing')
            t.json_message_like(r'^h', '/echo').json_message_unlike(r'^x', '/echo').close_ok()
            # Only the scheme is changed for the handshake, not URLs in the query
            t.websocket_ok('/ws/query?next=ws://a&other=wss://b').message_ok()
            t.message_is('next=ws://a&other=wss://b').close_ok()


def test_typed_options_match_signatures():
    """The typed keyword arguments of the request methods stay in sync with the actual signatures."""
    for kwargs, method in ((RequestKwargs, UserAgent.request), (WebSocketKwargs, UserAgent.websocket)):
        params = inspect.signature(method).parameters.values()
        assert set(kwargs.__annotations__) == {p.name for p in params if p.kind == p.KEYWORD_ONLY}
