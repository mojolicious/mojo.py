"""A complete application using all features together, based on the support/full_app directory."""

import asyncio
import re
from pathlib import Path

import pytest

from mojolicious import App, HTTPError, UserAgentError

HOME = Path(__file__).parent / 'support' / 'full_app'

app = App(home=HOME, secrets=['s3cret'])
app.router.namespaces = ['support.full_app.controllers']
app.defaults['title'] = 'Default'
app.models.started = False


@app.on_start
async def start(app):
    app.models.started = True


@app.helper
def greeting(ctx, name):
    return f'Hello {name}!'


@app.helper('reply.shout')
async def shout(ctx, text):
    await ctx.render(text=text.upper())


@app.hook('dispatch:before')
async def before(ctx):
    ctx.res.set('X-Mojo', 'yes')
    if ctx.req.path == '/intercepted':
        await ctx.render(text='Intercepted!')
        return True


@app.get('/')
async def index(ctx):
    await ctx.render(text='Hello World!')


app.get('/example').to('example#welcome').name('welcome')
app.get('/auto').to('example#auto')


@app.get('/started')
async def started(ctx):
    await ctx.render(json={'started': ctx.models.started})


@app.get('/helpers')
async def helpers(ctx):
    await ctx.reply.shout(ctx.greeting('Mojo'))


@app.any(['GET', 'POST'], '/params')
async def params(ctx):
    params = await ctx.params()
    await ctx.render(json={'foo': params.get('foo'), 'all': params.get_all('foo')})


@app.put('/json')
async def json_echo(ctx):
    await ctx.render(json={'echo': await ctx.req.json()}, status=201)


@app.post('/upload')
async def upload(ctx):
    uploads = [upload async for upload in ctx.req.files()]
    form = await ctx.req.form()
    content = await uploads[0].read()
    await ctx.render(json={'name': uploads[0].name, 'filename': uploads[0].filename, 'size': uploads[0].size,
                           'content': content.decode(), 'title': form.get('title')})  # fmt: skip


@app.get('/user/:id', id=r'\d+').name('user')
async def user(ctx):
    await ctx.render(text=f'User {ctx.stash["id"]}: {ctx.url_for("user", id=24)} {ctx.url_for("current")}')


@app.get('/files/*path')
async def files(ctx):
    await ctx.render(text=ctx.stash['path'])


@app.get('/format', ext=['html', 'json'])
async def fmt(ctx):
    await ctx.render(text=ctx.stash.get('ext') or 'none')


app.get('/variants').to('example#variants', view='example/variants')
app.get('/data', ext=['html', 'json']).to('example#data', ext='html')


@app.get('/variant')
async def variant(ctx):
    await ctx.render(view='example/variants', variant=ctx.req.query.get('v'))


@app.get('/negotiate')
async def negotiate(ctx):
    await ctx.respond_to(
        json={'json': {'format': 'json'}},
        html=lambda ctx: ctx.render(text='<html>'),
        xml={'text': '<hello>world</hello>', 'format': 'xml'},
        any={'text': 'any', 'status': 406},
    )


async def authenticate(ctx):
    if ctx.req.query.get('pass') != 'secret':
        await ctx.render(text='Denied', status=401)
        return False
    ctx.stash['user'] = 'kraih'


admin = app.under('/admin').to(authenticate)


@admin.get('/dashboard')
async def dashboard(ctx):
    await ctx.render(text=f'Dashboard for {ctx.stash["user"]}')


@app.get('/host').requires(host=r'^mojolicious\.org')
async def host(ctx):
    await ctx.render(text='Host matched')


@app.get('/host')
async def no_host(ctx):
    await ctx.render(text='Host did not match')


@app.get('/redirect')
async def redirect(ctx):
    await ctx.redirect_to('user', id=23)


@app.get('/redirect/path')
async def redirect_path(ctx):
    await ctx.redirect_to('/user/日本 x')


@app.any('/any')
async def any_method(ctx):
    await ctx.render(text='Any method')


@app.get('/session')
async def session(ctx):
    session = ctx.session
    session['counter'] = session.get('counter', 0) + 1
    await ctx.render(text=f'Counter: {session["counter"]}')


@app.get('/flash')
async def flash(ctx):
    flash = ctx.flash
    message = flash.get('message', 'none')
    flash['message'] = 'flashed'
    await ctx.render(text=message)


@app.get('/logout')
async def logout(ctx):
    ctx.session['expires'] = 1
    await ctx.render(text='Bye')


@app.get('/form')
async def form(ctx):
    await ctx.render(view='form')


@app.post('/save').name('save')
async def save(ctx):
    v = await ctx.validation()
    v.csrf_protect()
    v.required('name', 'trim').size(2, 5)
    if v.has_error():
        return await ctx.render(view='form', status=400)
    await ctx.render(text=f'Saved {v.get("name")}')


@app.post('/schema')
async def schema(ctx):
    result = ctx.schema({'type': 'object', 'properties': {'n': {'type': 'number'}}, 'required': ['n']})(
        await ctx.req.json()
    )
    await ctx.render(json={'valid': result.is_valid, 'errors': [e.message for e in result.errors]})


@app.get('/deep')
async def deep(ctx):
    def recurse(depth):
        return recurse(depth - 1) if depth else 1 / 0

    recurse(9)


@app.get('/boom')
async def boom(ctx):
    raise ValueError('Boom!')


@app.get('/bad')
async def bad(ctx):
    raise HTTPError(400, 'Bad input')


@app.get('/gzip')
async def gzip(ctx):
    await ctx.render(text='a' * 2000)


@app.get('/stream')
async def stream(ctx):
    async def chunks():
        for chunk in ['Hello', ' ', 'World']:
            yield chunk.encode()

    await ctx.res.type('text/plain').send(chunks())


@app.get('/file')
async def send_file(ctx):
    await ctx.send_file(HOME / 'public' / 'hello.txt')


@app.get('/sse')
async def sse(ctx):
    await ctx.write_sse('first')
    await ctx.write_sse(comment='keep alive')
    await ctx.write_sse('second', type='greeting', id='2')
    ctx.finish_sse()


@app.websocket('/echo')
async def echo(ctx):
    ws = await ctx.accept()
    async for message in ws:
        await ws.send(f'echo: {message}')


@app.websocket('/json')
async def json_ws(ctx):
    ws = await ctx.accept(json=True)
    async for data in ws:
        data['hello'] = 'world'
        await ws.send(data)


@app.websocket('/events')
async def events(ctx):
    ws = await ctx.accept()
    async for message in ws:
        await ws.send(message[::-1])


@app.websocket('/protocols')
async def protocols(ctx):
    ws = await ctx.accept(protocols=['baz', 'bar', 'foo'])
    await ws.send(str(ws.protocol))
    await ws.close(4000)


@app.websocket('/ws-boom')
async def ws_boom(ctx):
    ws = await ctx.accept()
    await ws.receive()
    raise ValueError('WebSocket boom!')


@pytest.fixture(scope='module')
def server():
    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestBasics:
    def test_text(self, t):
        t.get_ok('/').status_is(200).type_is('text/plain; charset=utf-8').header_is('X-Mojo', 'yes')
        t.body_is('Hello World!').header_is('Content-Length', '12')
        t.head_ok('/').status_is(200).header_is('Content-Length', '12').body_is('')

    def test_startup_hook(self, t):
        t.get_ok('/started').json_is(True, '/started')

    def test_hook_intercepts(self, t):
        t.get_ok('/intercepted').status_is(200).body_is('Intercepted!')

    def test_helpers(self, t):
        t.get_ok('/helpers').body_is('HELLO MOJO!')

    def test_not_found(self, t):
        t.get_ok('/missing').status_is(404).body_is('Not Found')
        t.get_ok('/user/abc').status_is(404)
        t.post_ok('/').status_is(404)

    def test_exceptions(self, t, caplog):
        t.get_ok('/boom').status_is(500).body_like(r'ValueError: Boom!')
        assert 'Server error' in caplog.text
        t.get_ok('/bad').status_is(400).body_like('Bad input')

    def test_method_override(self, t):
        t.post_ok('/json?_method=PUT', json={'a': 1}).status_is(201).json_is({'echo': {'a': 1}})

    def test_method_override_cannot_poison_routing_cache(self, t):
        t.get_ok('/Y:/any').status_is(404)
        t.post_ok('/any?_method=GET:/Y').status_is(200).body_is('Any method')
        t.get_ok('/Y:/any').status_is(404)


class TestRouting:
    def test_placeholders(self, t):
        t.get_ok('/user/23').status_is(200).body_is('User 23: /user/24 /user/23')
        t.get_ok('/files/foo/bar.txt').body_is('foo/bar.txt')

    def test_formats(self, t):
        t.get_ok('/format.html').body_is('html')
        t.get_ok('/format.json').body_is('json')
        t.get_ok('/format.xml').status_is(404)
        t.get_ok('/format').status_is(404)

    def test_under(self, t):
        t.get_ok('/admin/dashboard').status_is(401).body_is('Denied')
        t.get_ok('/admin/dashboard?pass=secret').status_is(200).body_is('Dashboard for kraih')

    def test_conditions(self, t):
        t.get_ok('/host').body_is('Host did not match')
        t.get_ok('/host', headers={'Host': 'mojolicious.org'}).body_is('Host matched')

    def test_redirect(self, t):
        t.get_ok('/redirect').status_is(302).header_like('Location', r'^http://127\.0\.0\.1:\d+/user/23$')
        t.get_ok('/redirect/path').status_is(302)
        t.header_like('Location', r'^http://127\.0\.0\.1:\d+/user/%E6%97%A5%E6%9C%AC%20x$')


class TestRequests:
    def test_params(self, t):
        t.get_ok('/params?foo=bar&foo=baz').json_is({'foo': 'bar', 'all': ['bar', 'baz']})
        t.post_ok('/params?foo=bar', form={'foo': 'yada'}).json_is(['bar', 'yada'], '/all')

    def test_upload(self, t):
        t.post_ok('/upload', form={'title': 'Hi'}, files={'file': ('test.txt', b'Hello!', 'text/plain')})
        t.status_is(200).json_is(
            {'name': 'file', 'filename': 'test.txt', 'size': 6, 'content': 'Hello!', 'title': 'Hi'}
        )

    def test_json_schema(self, t):
        t.post_ok('/schema', json={'n': 1}).json_is({'valid': True, 'errors': []})
        t.post_ok('/schema', json={'n': 'x'}).json_is(False, '/valid').json_has('/errors/0')

    def test_session_and_flash(self, t):
        t.get_ok('/session').body_is('Counter: 1').header_like('Set-Cookie', r'^mojolicious=.+--[0-9a-f]+;')
        t.get_ok('/session').body_is('Counter: 2')
        t.get_ok('/flash').body_is('none')
        t.get_ok('/flash').body_is('flashed')
        t.get_ok('/logout').body_is('Bye')
        t.get_ok('/session').body_is('Counter: 1')

    def test_forged_session(self, t):
        t.get_ok('/session', headers={'Cookie': 'mojolicious=eyJjb3VudGVyIjo5OX0--forged'}).body_is('Counter: 1')

    def test_form_validation_and_csrf(self, t):
        t.get_ok('/form').status_is(200).element_exists('form[action="/save"][method="POST"]')
        t.element_exists('input[name="name"]').element_exists('input[type=checkbox][name=agree]')
        t.element_exists('select[name=color] option[value=b]')
        token = t.dom.at('input[name=csrf_token]').attr['value']
        t.post_ok('/save', form={'name': 'Sebastian', 'csrf_token': token}).status_is(400)
        t.element_exists('input.field-with-error[name=name][value=Sebastian]')
        t.post_ok('/save', form={'name': ' sri ', 'agree': 'on', 'color': 'b', 'csrf_token': token})
        t.status_is(200).body_is('Saved sri')
        t.post_ok('/save', form={'name': 'sri', 'csrf_token': 'wrong'}).status_is(400)

    def test_csrf_token_masking_and_header(self, t):
        t.get_ok('/form')
        first = t.dom.at('input[name=csrf_token]').attr['value']
        second = t.get_ok('/form').dom.at('input[name=csrf_token]').attr['value']
        assert first != second
        t.post_ok('/save', form={'name': 'sri', 'csrf_token': first}).status_is(200)
        t.post_ok('/save', form={'name': 'sri'}, headers={'X-CSRF-Token': second}).status_is(200).body_is('Saved sri')
        t.post_ok('/save', form={'name': 'sri'}, headers={'X-CSRF-Token': 'wrong'}).status_is(400)


class TestRendering:
    def test_views_and_layouts(self, t):
        t.get_ok('/example').status_is(200).type_is('text/html; charset=utf-8')
        t.text_is('title', 'Example').text_is('h1', 'Welcome!').element_exists('head meta[name=x]')
        t.element_exists('nav.home').attr_is('a.nav', 'href', '/')

    def test_auto_render(self, t):
        t.get_ok('/auto').status_is(200).text_is('p', 'Automatic')

    def test_formats_select_views(self, t):
        t.get_ok('/data').status_is(200).type_is('text/html; charset=utf-8').text_is('p', 'html')
        t.get_ok('/data.json').status_is(200).type_is('application/json; charset=utf-8').json_is({'format': 'json'})
        app.exception_format = 'html'
        try:
            t.get_ok('/boom.json').status_is(404)
            t.get_ok('/missing.json').status_is(404).type_is('text/html; charset=utf-8')
        finally:
            app.exception_format = 'txt'

    def test_variants(self, t):
        t.get_ok('/variant').body_like('Desktop')
        t.get_ok('/variant?v=phone').body_like('Phone')
        t.get_ok('/variant?v=tablet').body_like('Desktop')

    def test_content_negotiation(self, t):
        t.get_ok('/negotiate', headers={'Accept': 'application/json'}).json_is({'format': 'json'})
        t.get_ok('/negotiate', headers={'Accept': 'text/html'}).body_is('<html>')
        t.get_ok('/negotiate', headers={'Accept': 'image/png'}).status_is(406).body_is('any')
        t.type_is('text/plain; charset=utf-8')
        t.get_ok('/negotiate', headers={'Accept': 'application/xml'}).type_is('application/xml')
        t.body_is('<hello>world</hello>')

    def test_gzip(self, t):
        t.get_ok('/gzip', headers={'Accept-Encoding': 'gzip'}).status_is(200).header_is('Content-Encoding', 'gzip')
        t.header_is('Vary', 'Accept-Encoding').body_is('a' * 2000)
        t.get_ok('/gzip', headers={'Accept-Encoding': 'identity'}).header_exists_not('Content-Encoding')

    def test_streaming(self, t):
        t.get_ok('/stream').status_is(200).body_is('Hello World')

    def test_debug_pages(self, t):
        app.exception_format = 'html'
        try:
            t.get_ok('/missing?a=b').status_is(404).text_like('h2', 'Page Not Found').element_exists('td pre')
            t.header_exists_not('Set-Cookie').element_exists('html[data-bs-theme=light]')
            t.text_is('.failed-request', 'No route could generate a response for GET /missing')
            t.text_like('#request .language-python', r"\{'a': 'b'\}").text_like('.mojo-terminal pre span', r'\[trace\]')
            # Only the first few routes are visible right away
            t.element_count_is('.route-list > table [data-route]', 15).element_exists('#more-routes [data-route]')
            t.element_exists('[data-route="/echo WebSocket echo"] .name-generated')
            t.element_exists('[data-route="/example GET welcome"] .name-custom')
            t.get_ok('/boom').status_is(500).text_like('#error', 'ValueError: Boom!')
            t.text_like('#context .important code', 'Boom!').element_count_is('.mojo-frames > table tr', 5)
            t.element_exists_not('#frames').text_like('.mojo-log-error', 'ValueError: Boom!')
            t.get_ok('/missing', headers={'Cookie': 'mojo_theme=dark'}).element_exists('html[data-bs-theme=dark]')
            t.get_ok('/deep').status_is(500).element_count_is('.mojo-frames > table tr', 5)
            t.element_exists('#frames tr').text_is('#trace .tap-more', 'Show 10 more')
            # Static files used by the page
            for selector, name in (('script', 'src'), ('link[rel=stylesheet]', 'href')):
                t.get_ok('/missing')
                t.get_ok(t.run(t.res.html()).at(selector).attr[name]).status_is(200)
            # Broken and already consumed request bodies
            headers = {'Content-Type': 'multipart/form-data; boundary=b'}
            t.post_ok('/missing', headers=headers, body=b'--x\r\ngarbage').status_is(404)
            t.text_like('#request tr:nth-child(5) .value pre', '^HTTPError: ').text_like('h2', 'Page Not Found')
            app.mode = 'production'
            t.get_ok('/missing').status_is(404).element_exists('#not-found')
            t.get_ok('/boom').status_is(500).element_exists('#raptor')
        finally:
            app.mode = 'development'
            app.exception_format = 'txt'


class TestStatic:
    def test_static_files(self, t):
        t.get_ok('/static/hello.txt').status_is(200).body_is('Hello Static!\n').header_is('Accept-Ranges', 'bytes')
        etag = t.res.get('ETag')
        t.get_ok('/static/hello.txt', headers={'If-None-Match': etag}).status_is(304).body_is('')
        t.get_ok('/static/hello.txt', headers={'Range': 'bytes=0-4'}).status_is(206).body_is('Hello')
        t.header_is('Content-Range', 'bytes 0-4/14')
        t.get_ok('/static/hello.txt', headers={'Range': 'bytes=-8'}).status_is(206).body_is('Static!\n')
        t.get_ok('/static/hello.txt', headers={'Range': 'bytes=20-'}).status_is(416)
        t.get_ok('/static/../test_app.py').status_is(404)
        t.get_ok('/static/mojo/favicon.ico').status_is(200).type_is('image/vnd.microsoft.icon')
        t.get_ok('/file').status_is(200).body_is('Hello Static!\n')

    def test_assets(self):
        ctx = app.new_mock_context()
        assert ctx.url_for_asset('app.js') == '/static/assets/app.development.js'
        assert ctx.url_for_file('hello.txt') == '/static/hello.txt'


class TestRealTime:
    def test_websocket(self, t):
        t.websocket_ok('/echo').send_ok('hi').message_ok().message_is('echo: hi')
        t.send_ok('again').message_ok().message_is('echo: again').close_ok()

    def test_websocket_json(self, t):
        t.websocket_ok('/json', json=True).send_ok({'test': 1}).message_ok().message_is({'test': 1, 'hello': 'world'})
        t.close_ok()

    def test_websocket_invalid_json(self, t, caplog):
        # Client errors do not get logged as server errors
        t.websocket_ok('/json').send_ok('not json').closed_ok(1007)
        t.websocket_ok('/json').send_ok('[' * 1_000_000).closed_ok(1007)
        assert not [record for record in caplog.records if record.levelname == 'ERROR']

    def test_websocket_events(self, t):
        t.websocket_ok('/events').send_ok('olleh').message_ok().message_is('hello').close_ok()

    def test_websocket_protocols(self, t):
        t.websocket_ok('/protocols', protocols=['foo', 'bar']).message_ok().message_is('bar').closed_ok(4000)
        t.websocket_ok('/protocols', protocols=['yada']).message_ok().message_is('None').closed_ok(4000)
        t.websocket_ok('/protocols').message_ok().message_is('None').closed_ok(4000)

    def test_websocket_exception(self, t, caplog):
        t.websocket_ok('/ws-boom').send_ok('hi').closed_ok(1011)
        assert 'WebSocket error' in caplog.text

    def test_websocket_not_found(self, t):
        with pytest.raises(UserAgentError, match='handshake failed with status 404'):
            t.websocket_ok('/missing')

    def test_server_sent_events(self, t):
        t.get_sse_ok('/sse').status_is(200).type_is('text/event-stream')
        t.sse_ok().sse_type_is('message').sse_text_is('first').sse_id_is(None)
        t.sse_ok().sse_type_is('greeting').sse_text_is('second').sse_id_is('2').sse_finished_ok()


class TestClient:
    def test_user_agent(self, t):
        async def request():
            res = await app.ua.get(t.url + '/user/23')
            html_res = await app.ua.get(t.url + '/example')
            title = (await html_res.html()).at('h1').text()
            async with app.ua.websocket(t.url.replace('http', 'ws') + '/echo') as ws:
                await ws.send('ua')
                message = await ws.receive()
            return res.status, await res.text(), title, message

        assert t.run(request()) == (200, 'User 23: /user/24 /user/23', 'Welcome!', 'echo: ua')

    def test_user_agent_cookies(self, t):
        async def request():
            app.ua.clear_cookies()
            return [await (await app.ua.get(t.url + '/session')).text() for _ in range(2)]

        assert t.run(request()) == ['Counter: 1', 'Counter: 2']

    def test_redirects(self, t):
        async def request():
            from mojolicious import UserAgent

            async with UserAgent(max_redirects=3) as ua:
                res = await ua.get(t.url + '/redirect')
                return res.status, await res.text()

        assert t.run(request()) == (200, 'User 23: /user/24 /user/23')


def test_mock_context():
    ctx = app.new_mock_context(path='/foo?bar=baz')
    assert ctx.url_for('user', id=3) == '/user/3'
    assert ctx.url_for('/foo', query={'a': 'b'}, fragment='c') == '/foo?a=b#c'
    for url in ['mailto:a@b.c', 'tel:123', '#top', '//cdn.example.com/x.js', 'https://mojolicious.org']:
        assert ctx.url_for(url) == url
    assert asyncio.run(ctx.tags.link_to('mailto:a@b.c', 'Mail')) == '<a href="mailto:a@b.c">Mail</a>'
    assert ctx.url_with('/x', query={'a': 'b'}) == '/x?bar=baz&a=b'
    ctx = app.new_mock_context(path='/foo?tag=a&tag=b&page=1')
    assert ctx.url_with('/x', query={'page': 2}) == '/x?tag=a&tag=b&page=2'
    assert ctx.url_with('/x', query={'tag': None, 'c': ['d', 'e']}) == '/x?page=1&c=d&c=e'
    assert ctx.greeting('test') == 'Hello test!'
    assert re.fullmatch(r'\d+-[0-9a-z]{6}', ctx.req.request_id)
    assert asyncio.run(ctx.tags.link_to('welcome', 'Example')) == '<a href="/example">Example</a>'


def test_test_ua_restores_exception_format():
    fresh = App(exception_format='json')
    with fresh.test_ua():
        assert fresh.exception_format == 'txt'
    assert fresh.exception_format == 'json'
