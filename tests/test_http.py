"""HTTP messages: headers, parameters, cookies, MIME types, bodies, requests, and limits."""

import asyncio
import base64
import gc
import gzip
import os
import tracemalloc
from pathlib import Path

import pytest

from mojolicious import App, Headers, HTTPError, Params
from mojolicious.body import Body, empty_stream
from mojolicious.cookie import parse_cookie, stringify_cookie
from mojolicious.mime import Mime
from mojolicious.request import ServerRequest

HOME = Path(__file__).parent / 'support' / 'full_app'


@pytest.fixture(scope='module')
def server():
    app = App()
    app.max_request_size = 1024

    @app.post('/echo')
    async def echo(ctx):
        await ctx.render(data=await ctx.req.buffer(), format='txt')

    @app.post('/stream-echo')
    async def stream_echo(ctx):
        ctx.req.max_message_size = None
        await ctx.res.send(ctx.req)

    @app.post('/stream-ignore')
    async def stream_ignore(ctx):
        async def chunks():
            yield b'ignored'

        await ctx.res.send(chunks())

    @app.post('/form')
    async def form(ctx):
        await ctx.render(json=(await ctx.req.form()).to_dict())

    @app.post('/json')
    async def json_body(ctx):
        await ctx.render(json=await ctx.req.json())

    @app.post('/yaml')
    async def yaml_body(ctx):
        await ctx.render(json=await ctx.req.yaml())

    @app.post('/limit')
    async def limit(ctx):
        ctx.req.max_message_size = 4
        await ctx.render(text=await ctx.req.text())

    @app.post('/twice')
    async def twice(ctx):
        await ctx.req.text()
        chunks = [chunk async for chunk in ctx.req]
        await ctx.render(text=str(len(chunks)))

    @app.any('/method')
    async def method(ctx):
        await ctx.render(text=ctx.req.method)

    @app.get('/☃')
    async def snowman(ctx):
        await ctx.render(text=f'Snowman {ctx.url_for("snowman")}')

    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestHeaders:
    def test_basics(self):
        headers = Headers([('Content-Type', 'text/plain'), ('X-Test', 'a'), ('x-test', 'b')])
        assert headers.get('content-type') == 'text/plain'
        assert headers.get('X-TEST') == 'a, b'
        assert headers.get_all('x-test') == ['a', 'b']
        headers.append('Set-Cookie', 'a=b').append('Set-Cookie', 'c=d').append('X-Test', 'c')
        assert headers.get_all('Set-Cookie') == ['a=b', 'c=d']
        assert headers.get_all('X-Test') == ['a, b, c']
        assert 'set-cookie' in headers
        assert str(Headers([('A', '1')])) == 'A: 1\r\n\r\n'
        assert Headers([('Connection', 'close'), ('Host', 'x')]).dehop().to_dict() == {'Host': 'x'}

    def test_item_access(self):
        headers = Headers([('X-Test', 'a'), ('x-test', 'b')])
        assert headers['X-TEST'] == 'a, b'
        headers['Content-Type'] = 'text/html'
        assert headers.get('content-type') == 'text/html'
        del headers['content-type']
        assert 'Content-Type' not in headers
        with pytest.raises(KeyError):
            headers['Content-Type']
        with pytest.raises(KeyError):
            del headers['Content-Type']

    @pytest.mark.parametrize(('name', 'value'), [('X-Test', 'a\r\nb: c'), ('X-Test', 'a\nb'), ('X\rTest', 'a')])
    def test_line_breaks(self, name, value):
        headers = Headers([('X-Test', 'a')])
        with pytest.raises(ValueError, match=r'Invalid characters in .+ header'):
            headers.set(name, value)
        with pytest.raises(ValueError, match=r'Invalid characters in .+ header'):
            headers.append(name, value)
        assert headers.to_dict() == {'X-Test': 'a'}

    def test_links(self):
        headers = Headers().set_links({'next': '/2', 'prev': '/0'})
        assert headers.get('Link') == '</2>; rel="next", </0>; rel="prev"'
        assert headers.get_links() == {'next': {'rel': 'next', 'link': '/2'}, 'prev': {'rel': 'prev', 'link': '/0'}}


class TestParams:
    def test_basics(self):
        params = Params('a=1&b=2&a=3&c=')
        assert params.get('a') == '1'
        assert params.get_all('a') == ['1', '3']
        assert params.to_dict() == {'a': '3', 'b': '2', 'c': ''}
        assert params.names() == ['a', 'b', 'c']
        assert str(params.without_empty()) == 'a=1&b=2&a=3'
        assert str(Params({'x': 'y z'}).append('x', '&')) == 'x=y+z&x=%26'
        assert not Params()

    def test_dunder_methods(self):
        params = Params('a=1&b=2')
        assert params
        assert 'a' in params
        assert repr(params) == "Params([('a', '1'), ('b', '2')])"
        assert str(params.set('a', '3')) == 'b=2&a=3'
        assert not Params()

    def test_item_access(self):
        params = Params('a=1&b=2&a=3&c=')
        assert params['a'] == '1'
        assert params['c'] == ''
        params['a'] = '4'
        assert params.get_all('a') == ['4']
        del params['a']
        assert 'a' not in params
        with pytest.raises(KeyError):
            params['a']
        with pytest.raises(KeyError):
            del params['a']


class TestCookies:
    def test_roundtrip(self):
        assert parse_cookie('a=b; c="d e"; f=%20; a=x') == {'a': 'b', 'c': 'd e', 'f': ' '}
        cookie = stringify_cookie('a', 'b c', path='/', http_only=True, same_site='lax', max_age=60)
        assert cookie == 'a=b%20c; HttpOnly; Max-Age=60; Path=/; SameSite=Lax'

    def test_quoted_values(self):
        assert parse_cookie('theme="dark,blue"; s=1') == {'theme': 'dark,blue', 's': '1'}
        assert parse_cookie('b="q\\"r"; c=""; d=') == {'b': 'q"r', 'c': '', 'd': ''}
        assert parse_cookie('=junk; junk; a=b,c=d') == {'a': 'b,c=d'}
        # Quotes do not protect semicolons
        assert parse_cookie('a="x; b=c"; d=e') == {'a': '"x', 'b': 'c"', 'd': 'e'}

    def test_multiple_headers(self):
        ctx = App().new_mock_context(headers=[('Cookie', 'a=b'), ('cookie', 'c=d,e')])
        assert ctx.req.cookies == {'a': 'b', 'c': 'd,e'}

    @pytest.mark.parametrize('options', [{'name': 'a;b'}, {'name': 'a', 'domain': 'b;c'}, {'name': 'a', 'path': '/;b'}])
    def test_invalid_characters(self, options):
        with pytest.raises(ValueError, match='Invalid characters in cookie'):
            stringify_cookie(value='works', **options)
        assert stringify_cookie('a', 'b;c') == 'a=b%3Bc'

    def test_cookie_options(self):
        app = App()
        ctx = app.new_mock_context()
        ctx.res.set_cookie('a', 'b', domain='example.com', partitioned=True, secure=True)
        assert ctx.res.headers.get('Set-Cookie') == 'a=b; Domain=example.com; Partitioned; Secure'


class TestMime:
    def test_detect(self):
        mime = Mime()
        assert mime.detect('application/json, text/html;q=0.9') == ['json', 'html']
        assert mime.detect('text/html;q=0.1, application/json') == ['json', 'html']
        assert mime.detect('application/xml, text/xml') == ['xml']
        # Not acceptable
        assert mime.detect('application/json;q=0, text/html') == ['html']
        assert mime.detect('application/json;q=0.0') == []
        assert mime.ext_type('xml') == 'application/xml'
        assert mime.ext_type('json') == 'application/json; charset=utf-8'
        assert mime.ext_type('png') == 'image/png'
        assert mime.ext_type('unknown-ext') is None


class TestBody:
    def body(self, chunks: list[bytes], headers: list[tuple[str, str]]) -> Body:
        async def stream():
            for chunk in chunks:
                yield chunk

        return Body(Headers(headers), stream())

    def test_limits_and_gzip(self):
        import gzip

        body = self.body([gzip.compress(b'Hello World!')], [('Content-Encoding', 'gzip')])
        assert asyncio.run(body.text()) == 'Hello World!'

        body = self.body([b'x' * 10], [])
        body.max_message_size = 5
        with pytest.raises(HTTPError, match='Maximum message size exceeded') as error:
            asyncio.run(body.buffer())
        assert error.value.status == 413

        body = self.body([gzip.compress(b'x' * 1000)], [('Content-Encoding', 'gzip')])
        body.max_message_size = 100
        with pytest.raises(HTTPError, match='Maximum message size exceeded') as error:
            asyncio.run(body.buffer())
        assert error.value.status == 413

        # Unpacked in multiple steps
        content = os.urandom(100_000) + b'x' * 300_000
        body = self.body([gzip.compress(content)], [('Content-Encoding', 'gzip')])
        assert asyncio.run(body.buffer()) == content

    def test_too_deeply_nested(self):
        for method in ('json', 'yaml'):
            with pytest.raises(HTTPError) as error:
                asyncio.run(getattr(self.body([b'[' * 1_000_000], []), method)())
            assert error.value.status == 400

    def test_form_parts_limit(self):
        urlencoded = [('Content-Type', 'application/x-www-form-urlencoded')]
        assert len(asyncio.run(self.body([b'&'.join([b'a=1'] * 1000)], urlencoded).form())) == 1000
        with pytest.raises(HTTPError, match='Maximum number of form parts exceeded') as error:
            asyncio.run(self.body([b'&'.join([b'a=1'] * 1001)], urlencoded).form())
        assert error.value.status == 413
        body = self.body([b'&'.join([b'a=1'] * 1001)], urlencoded)
        body.max_form_parts = None
        assert len(asyncio.run(body.form())) == 1001

        multipart = [('Content-Type', 'multipart/form-data; boundary=b')]
        part = b'--b\r\nContent-Disposition: form-data; name="f"; filename="f"\r\n\r\nx\r\n'
        body = self.body([part * 1000 + b'--b--\r\n'], multipart)

        async def count_files() -> int:
            return len([upload async for upload in body.files()])

        assert asyncio.run(count_files()) == 1000
        asyncio.run(body.close())
        body = self.body([part * 1001 + b'--b--\r\n'], multipart)
        with pytest.raises(HTTPError, match='Maximum number of form parts exceeded'):
            asyncio.run(body.form())
        # Fails again instead of returning a partial form, the body has already been consumed
        with pytest.raises(HTTPError, match='Maximum number of form parts exceeded'):
            asyncio.run(body.form())
        # Uploads parsed before the limit was reached are still released with the body
        asyncio.run(body.close())

    def test_broken_multipart(self):
        body = self.body([b'--x\r\ngarbage'], [('Content-Type', 'multipart/form-data; boundary=b')])
        with pytest.raises(HTTPError, match='Expected boundary character') as error:
            asyncio.run(body.form())
        assert error.value.status == 400

    def test_upload_too_large(self):
        # The upload in progress already went to a temporary file on disk, it must be closed right away
        head = b'--b\r\nContent-Disposition: form-data; name="f"; filename="f"\r\n\r\n'
        chunks = [head, *[b'x' * 65536] * 32, b'\r\n--b--\r\n']
        body = self.body(chunks, [('Content-Type', 'multipart/form-data; boundary=b')])
        body.max_message_size = 1536 * 1024
        with pytest.raises(HTTPError, match='Maximum message size exceeded'):
            asyncio.run(body.form())
        asyncio.run(body.close())
        gc.collect()

    def test_gzip_bomb(self):
        # 64 KiB of gzip data that unpacks to 64 MiB, it must not be unpacked all at once
        body = self.body([gzip.compress(b'\0' * 64 * 1024 * 1024)], [('Content-Encoding', 'gzip')])
        body.max_message_size = 1024 * 1024
        tracemalloc.start()
        try:
            with pytest.raises(HTTPError, match='Maximum message size exceeded'):
                asyncio.run(body.buffer())
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert peak < 8 * 1024 * 1024

    def test_parsers(self):
        assert asyncio.run(self.body([b'{"a":', b'1}'], []).json()) == {'a': 1}
        assert asyncio.run(self.body([b'a: 1\n'], []).yaml()) == {'a': 1}
        form = self.body([b'a=1&b=%20'], [('Content-Type', 'application/x-www-form-urlencoded')])
        assert asyncio.run(form.form()).to_dict() == {'a': '1', 'b': ' '}
        assert asyncio.run(self.body([b'<p>Hi</p>'], []).html()).at('p').text() == 'Hi'

    def test_invalid_parsers(self):
        # Broken bodies are a client error, not a server error
        for method, content in (('json', b'{bad'), ('json', b'\xff'), ('yaml', b'a: ['), ('yaml', b'a: 2020-13-45')):
            with pytest.raises(HTTPError, match='Invalid') as error:
                asyncio.run(getattr(self.body([content], []), method)())
            assert error.value.status == 400

    def test_upload(self, tmp_path: Path):
        content = (
            b'--b\r\nContent-Disposition: form-data; name="file"; filename="test.txt"\r\n'
            b'Content-Type: text/plain\r\n\r\nHello\r\n--b--\r\n'
        )
        body = self.body([content], [('Content-Type', 'multipart/form-data; boundary=b')])

        async def uploaded() -> None:
            upload = await body.upload('file')
            assert upload is not None
            assert repr(upload) == "Upload(name='file', filename='test.txt', size=5)"
            await upload.save(tmp_path / 'test.txt')
            assert await upload.read() == b'Hello'

            # Temporary files are gone once the body has been closed
            await body.close()
            with pytest.raises(ValueError):
                await upload.read()

        asyncio.run(uploaded())
        assert (tmp_path / 'test.txt').read_bytes() == b'Hello'

    def test_body(self):
        async def stream():
            yield b'<p>Hi</p>'

        body = Body(Headers(), stream())
        assert body.set('Content-Type', 'text/xml').get('content-type') == 'text/xml'
        assert asyncio.run(body.xml()).at('p').text() == 'Hi'
        assert asyncio.run(body.upload('missing')) is None

        async def twice():
            consumed = Body(Headers(), stream())
            [chunk async for chunk in consumed]
            await consumed.buffer()

        with pytest.raises(RuntimeError, match='already been consumed'):
            asyncio.run(twice())

    def test_multipart_upload_lookup(self):
        content = b'--b\r\nContent-Disposition: form-data; name="f"; filename="a.txt"\r\n\r\nData\r\n--b--\r\n'

        async def stream():
            yield content

        body = Body(Headers([('Content-Type', 'multipart/form-data; boundary=b')]), stream())
        upload = asyncio.run(body.upload('f'))
        assert upload is not None
        assert upload.content_type == 'application/octet-stream'
        asyncio.run(body.close())


class TestRequests:
    def test_request(self):
        auth = base64.b64encode(b'sri:secret').decode()
        req = ServerRequest(
            method='GET', path='/', query_string='a=1', headers=Headers([('Authorization', f'Basic {auth}')])
        )
        assert req.url == '/?a=1'
        assert req.userinfo == 'sri:secret'
        assert ServerRequest(method='GET', path='/', headers=Headers([('Authorization', 'Basic %%%')])).userinfo is None
        # Authentication schemes are case-insensitive, and the scheme has to come first
        for scheme in ('basic', 'BASIC'):
            headers = Headers([('Authorization', f'{scheme}  {auth}')])
            assert ServerRequest(method='GET', path='/', headers=headers).userinfo == 'sri:secret'
        headers = Headers([('Authorization', f'Bearer Basic {auth}')])
        assert ServerRequest(method='GET', path='/', headers=headers).userinfo is None
        assert ServerRequest(method='GET', path='/').userinfo is None
        assert asyncio.run(ServerRequest(method='GET', path='/').text()) == ''
        assert asyncio.run(Body(Headers(), empty_stream()).buffer()) == b''

    def test_invalid_body(self, t):
        t.post_ok('/json', body=b'{"a":1}').status_is(200).json_is({'a': 1})
        t.post_ok('/json', body=b'{bad').status_is(400)
        t.post_ok('/yaml', body=b'a: [').status_is(400)

    def test_methods(self, t):
        t.get_ok('/method?_method=PUT').body_is('GET')
        t.query_ok('/method').body_is('QUERY')

    def test_iri(self, t):
        t.get_ok('/☃').status_is(200).body_is('Snowman /%E2%98%83')


class TestLimits:
    def test_body_limits(self, t):
        t.post_ok('/echo', body=b'x' * 1024).status_is(200)
        t.post_ok('/echo', body=b'x' * 1025).status_is(413).body_like('Maximum message size exceeded')
        t.post_ok('/form', form={'a': 'x' * 2000}).status_is(413)
        t.post_ok('/form', files={'a': ('a.txt', b'x' * 2000)}).status_is(413)
        t.post_ok('/echo', body=gzip.compress(b'x' * 2000), headers={'Content-Encoding': 'gzip'}).status_is(413)
        t.post_ok('/limit', body=b'1234').status_is(200).body_is('1234')
        t.post_ok('/limit', body=b'12345').status_is(413)

    def test_streamed_request_body(self, t):
        # Streaming responses must not lose the parts of the request body that would be drained for other responses
        t.post_ok('/stream-echo', body=b'hello').status_is(200).body_is('hello')
        body = os.urandom(2 * 1024 * 1024)
        t.post_ok('/stream-echo', body=body).status_is(200).body_is(body)
        # Unread request bodies are only buffered up to a limit
        t.post_ok('/stream-ignore', body=body).status_is(200).body_is('ignored')

    def test_body_consumed_twice(self, t):
        t.post_ok('/twice', body=b'Hello').status_is(200).body_is('1')
