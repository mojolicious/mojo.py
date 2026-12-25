"""Sessions, flash, and signed cookies."""

import asyncio
import json
from pathlib import Path

import pytest

from mojolicious import App
from mojolicious.session import _decrypt, _encrypt, sign

HOME = Path(__file__).parent / 'support' / 'full_app'


class TestSessions:
    @pytest.mark.parametrize('encrypted', [False, True])
    def test_roundtrip_and_expiration(self, encrypted: bool):
        app = App(secrets=['new', 'old'])
        app.session.encrypted = encrypted

        @app.get('/set')
        async def set_session(ctx):
            ctx.session.update(user='sri', expiration=120)
            await ctx.render(text='ok')

        @app.get('/get')
        async def get_session(ctx):
            await ctx.render(text=ctx.session.get('user', 'none'))

        with app.test_ua() as t:
            t.get_ok('/set').header_like('Set-Cookie', r'^mojolicious=.+; Expires=.+; HttpOnly; Path=/; SameSite=Lax$')
            cookie = t.res.get('Set-Cookie').split(';')[0]
            t.get_ok('/get', headers={'Cookie': cookie}).body_is('sri')
            app.secrets = ['newer', 'new']
            t.get_ok('/get', headers={'Cookie': cookie}).body_is('sri')
            app.secrets = ['unrelated']
            t.get_ok('/get', headers={'Cookie': cookie}).body_is('none')

    def test_expired(self):
        app = App()
        app.session.expiration = -1

        @app.get('/')
        async def index(ctx):
            session = ctx.session
            session['visits'] = session.get('visits', 0) + 1
            await ctx.render(text=str(session['visits']))

        with app.test_ua() as t:
            t.get_ok('/').body_is('1')
            cookie = t.res.get('Set-Cookie').split(';')[0]
            t.get_ok('/', headers={'Cookie': cookie}).body_is('1')

    def test_browser_session_and_custom_expires(self):
        app = App()

        @app.get('/browser')
        async def browser(ctx):
            ctx.session.update(user='sri', expiration=0)
            await ctx.render(text='ok')

        @app.get('/custom')
        async def custom(ctx):
            ctx.session.update(user='kraih', expires=4102444800)
            await ctx.render(text='ok')

        @app.get('/get')
        async def get_session(ctx):
            await ctx.render(text=ctx.session.get('user', 'none'))

        with app.test_ua() as t:
            t.get_ok('/browser').header_like('Set-Cookie', r'^mojolicious=[^;]+; HttpOnly; Path=/; SameSite=Lax$')
            cookie = t.res.get('Set-Cookie').split(';')[0]
            t.get_ok('/get', headers={'Cookie': cookie}).body_is('sri')

            t.get_ok('/custom').header_like('Set-Cookie', r'; Expires=Fri, 01 Jan 2100 00:00:00 GMT;')
            cookie = t.res.get('Set-Cookie').split(';')[0]
            t.get_ok('/get', headers={'Cookie': cookie}).body_is('kraih')

            app.session.expiration = 0
            t.get_ok('/get', headers={'Cookie': cookie}).body_is('kraih')

    def test_invalid_cookies(self):
        app = App(secrets=['s3cret'])

        @app.get('/')
        async def index(ctx):
            await ctx.render(text=json.dumps(ctx.session))

        def signed(value: str) -> str:
            return f'mojolicious={sign("s3cret", "mojolicious", value)}'

        with app.test_ua() as t:
            t.get_ok('/', headers={'Cookie': signed('not json')}).body_is('{}')
            t.get_ok('/', headers={'Cookie': signed('[1, 2]')}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=%%%--abc'}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=nosignature'}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=YWJj--%C3%A9'}).status_is(200).body_is('{}')
            app.session.encrypted = True
            t.get_ok('/', headers={'Cookie': 'mojolicious=nonce'}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=YWJj--YWJj'}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=%%%--abc'}).body_is('{}')

    def test_encrypted_roundtrip(self):
        # URL-safe base64 can contain "--", which used to break about 5% of all encrypted cookies
        for i in range(2000):
            value = f'{{"user":"sri","n":{i}}}'
            assert _decrypt(['s3cret'], 'session', _encrypt('s3cret', 'session', value)) == value

    def test_encrypted_values_belong_to_one_cookie(self):
        encrypted = _encrypt('s3cret', 'session', 'works')
        assert _decrypt(['s3cret'], 'session', encrypted) == 'works'
        assert _decrypt(['s3cret'], 'other', encrypted) is None
        assert _decrypt(['s3cret'], '', encrypted) is None

    def test_flash(self):
        app = App()
        ctx = app.new_mock_context()

        async def flash():
            session = ctx.session
            session['flash'] = {'message': 'Hi'}
            flash = ctx.flash
            flash['next'] = 'value'
            return 'message' in flash, flash['message'], 'missing' in flash, session['next_flash']

        assert asyncio.run(flash()) == (True, 'Hi', False, {'next': 'value'})

    def test_signed_cookies_and_cookie_domain(self):
        app = App(secrets=['new', 'old'])
        app.session.cookie_domain = 'example.com'

        @app.get('/set')
        async def set_cookie(ctx):
            ctx.set_signed_cookie('user', 'sri', path='/')
            ctx.session['visited'] = True
            await ctx.render(text='ok')

        @app.get('/get')
        async def get_cookie(ctx):
            await ctx.render(text=str(ctx.signed_cookie('user')))

        with app.test_ua() as t:
            t.get_ok('/set')
            cookies = t.res.headers.get_all('Set-Cookie')
            assert cookies[0].startswith('user=') and cookies[0].endswith('; Path=/')
            assert '; Domain=example.com;' in cookies[1]
            t.get_ok('/get', headers={'Cookie': cookies[0].split(';')[0]}).body_is('sri')
            t.get_ok('/get', headers={'Cookie': 'user=sri--forged'}).body_is('None')
            t.get_ok('/get', headers={'Cookie': 'user=sri--%C3%A9'}).status_is(200).body_is('None')

    def test_signed_cookies_are_bound_to_their_name(self):
        app = App(secrets=['s3cret'])

        @app.get('/theme')
        async def theme(ctx):
            ctx.set_signed_cookie('theme', ctx.req.query.get('t'))
            await ctx.render(text='ok')

        @app.get('/session')
        async def session(ctx):
            await ctx.render(text=json.dumps(ctx.session))

        @app.get('/other')
        async def other(ctx):
            await ctx.render(text=str(ctx.signed_cookie('other')))

        with app.test_ua() as t:
            t.get_ok('/theme', query={'t': '{"user":"admin","expires":4102444800}'})
            value = t.res.get('Set-Cookie').split(';')[0].split('=', 1)[1]
            t.get_ok('/session', headers={'Cookie': f'mojolicious={value}'}).body_is('{}')
            t.get_ok('/other', headers={'Cookie': f'other={value}'}).body_is('None')

    def test_cookie_too_big(self, caplog):
        app = App(secrets=['s3cret'])

        @app.get('/')
        async def index(ctx):
            ctx.session['data'] = ctx.req.query.get('data')
            await ctx.render(text='ok')

        with app.test_ua() as t:
            t.get_ok('/', query={'data': 'x' * 2000}).status_is(200)
            assert 'bigger than 4KiB' not in caplog.text
            t.get_ok('/', query={'data': 'x' * 5000}).status_is(200)
            assert 'Cookie "mojolicious" is bigger than 4KiB' in caplog.text

    def test_insecure_secret_warning(self, caplog):
        App().warmup()
        assert 'Your secret passphrase needs to be changed' in caplog.text
        caplog.clear()
        App(secrets=['s3cret']).warmup()
        assert 'secret passphrase' not in caplog.text
