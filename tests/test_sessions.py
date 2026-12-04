"""Sessions, flash, and signed cookies."""

import asyncio
import json
from pathlib import Path

import pytest

from mojolicious import (
    App,
)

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

    def test_invalid_cookies(self):
        app = App(secrets=['s3cret'])

        @app.get('/')
        async def index(ctx):
            await ctx.render(text=json.dumps(ctx.session))

        def signed(value: bytes) -> str:
            from mojolicious.session import _b64encode, _hmac

            encoded = _b64encode(value)
            return f'mojolicious={encoded}--{_hmac("s3cret", encoded)}'

        with app.test_ua() as t:
            t.get_ok('/', headers={'Cookie': signed(b'not json')}).body_is('{}')
            t.get_ok('/', headers={'Cookie': signed(b'[1, 2]')}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=%%%--abc'}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=nosignature'}).body_is('{}')
            app.session.encrypted = True
            t.get_ok('/', headers={'Cookie': 'mojolicious=nonce'}).body_is('{}')
            t.get_ok('/', headers={'Cookie': 'mojolicious=YWJj--YWJj'}).body_is('{}')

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
