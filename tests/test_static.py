"""Static files."""

import asyncio
from pathlib import Path

import pytest

from mojolicious import App, Headers
from mojolicious.request import ServerRequest
from mojolicious.response import ServerResponse

HOME = Path(__file__).parent / 'support' / 'full_app'


@pytest.fixture(scope='module')
def app():
    return App(home=HOME)


@pytest.fixture(scope='module')
def server(app):
    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestStatic:
    def dispatch(self, app, path: str, method: str = 'GET', headers: list[tuple[str, str]] | None = None):
        sent: list[ServerResponse] = []

        async def sender(res, body):
            sent.append(res)

        async def run():
            req = ServerRequest(method=method, path=path, headers=Headers(headers or []))
            ctx = app.new_context(req, ServerResponse(sender))
            served = await app.static.dispatch(ctx)
            return served, (sent[0].status_code if sent else None)

        return asyncio.run(run())

    def test_traversal(self, app):
        assert self.dispatch(app, '/static/hello.txt') == (True, 200)
        assert self.dispatch(app, '/static/../test_app.py') == (False, None)
        assert self.dispatch(app, '/static/assets/../hello.txt') == (False, None)
        assert self.dispatch(app, '/static/..\\hello.txt') == (False, None)
        assert self.dispatch(app, '/static//etc/hosts') == (False, None)
        assert self.dispatch(app, '/static///etc/hosts') == (False, None)
        # Drive letters would replace the public directory on Windows
        assert self.dispatch(app, '/static/C:/Windows/win.ini') == (False, None)
        # Only canonical paths are served
        assert self.dispatch(app, '/static//hello.txt') == (False, None)
        assert self.dispatch(app, '/static/hello.txt/') == (False, None)
        assert self.dispatch(app, '/static/assets//app.development.js') == (False, None)
        assert self.dispatch(app, '/static/assets/./app.development.js') == (False, None)
        assert self.dispatch(app, '/static/assets/app.development.js') == (True, 200)
        assert self.dispatch(app, '/static/assets') == (False, None)
        assert self.dispatch(app, '/static/') == (False, None)
        assert self.dispatch(app, '/static/hello.txt', method='POST') == (False, None)

    def test_conditional_get(self, t):
        t.get_ok('/static/hello.txt').status_is(200)
        etag = t.res.get('ETag')
        modified = t.res.get('Last-Modified')
        t.get_ok('/static/hello.txt', headers={'If-None-Match': f'W/{etag}'}).status_is(304)
        t.get_ok('/static/hello.txt', headers={'If-None-Match': f'"foo", {etag}'}).status_is(304)
        t.get_ok('/static/hello.txt', headers={'If-None-Match': f'"foo"\t ,{etag} , "bar"'}).status_is(304)
        t.get_ok('/static/hello.txt', headers={'If-None-Match': '*'}).status_is(304)
        t.get_ok('/static/hello.txt', headers={'If-None-Match': '"foo"'}).status_is(200)
        t.get_ok('/static/hello.txt', headers={'If-Modified-Since': modified}).status_is(304)
        t.get_ok('/static/hello.txt', headers={'If-Modified-Since': 'Thu, 01 Jan 1970 00:00:00 GMT'}).status_is(200)
        t.get_ok('/static/hello.txt', headers={'If-Modified-Since': 'invalid'}).status_is(200)
        headers = {'If-Modified-Since': f'Sun, 06 Nov {"9" * 20} 08:49:37 GMT'}
        t.get_ok('/static/hello.txt', headers=headers).status_is(200)
        # Dates without a time zone are GMT
        t.get_ok('/static/hello.txt', headers={'If-Modified-Since': 'Sun, 06 Nov 2094 08:49:37 -0000'}).status_is(304)
        t.get_ok('/static/hello.txt', headers={'If-Modified-Since': 'Thu, 01 Jan 1970 00:00:00 -0000'}).status_is(200)
        # A changed ETag wins over a matching date
        headers = {'If-None-Match': '"changed"', 'If-Modified-Since': modified}
        t.get_ok('/static/hello.txt', headers=headers).status_is(200)

    @pytest.mark.parametrize(
        ('range_', 'status', 'body'),
        [
            ('bytes=-100', 206, 'Hello Static!\n'),
            ('bytes=5-999', 206, ' Static!\n'),
            ('bytes=4-4', 206, 'o'),
            ('bytes=0-0', 206, 'H'),
            ('bytes=-', 200, 'Hello Static!\n'),
            ('invalid', 200, 'Hello Static!\n'),
        ],
    )
    def test_ranges(self, t, range_, status, body):
        t.get_ok('/static/hello.txt', headers={'Range': range_}).status_is(status).body_is(body)

    @pytest.mark.parametrize('range_', ['bytes=4-1', 'bytes=99-', 'bytes=14-20'])
    def test_unsatisfiable_ranges(self, t, range_):
        t.get_ok('/static/hello.txt', headers={'Range': range_}).status_is(416).header_is('Content-Range', 'bytes */14')


class TestAssets:
    def test_static_hooks_and_dev_assets(self, tmp_path: Path):
        (tmp_path / 'public' / 'assets').mkdir(parents=True)
        (tmp_path / 'public' / 'assets' / 'app.js').write_text('js')
        (tmp_path / 'public' / 'secret.txt').write_text('secret')
        app = App(home=tmp_path)

        @app.hook('static:before')
        async def protect(ctx, path):
            if path.name == 'secret.txt':
                await ctx.render(text='Protected', status=403)
                return True

        with app.test_ua() as t:
            t.get_ok('/static/assets/app.js').status_is(200).header_is('Cache-Control', 'no-cache')
            t.get_ok('/static/secret.txt').status_is(403).body_is('Protected')
            app.mode = 'production'
            t.get_ok('/static/assets/app.js').status_is(200).header_exists_not('Cache-Control')
