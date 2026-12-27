"""Renderer, Jinja templates, layouts, formats, compression, exception pages, and files."""

import asyncio
import gzip
import os
from pathlib import Path

import pytest

from mojolicious import App, HTTPError
from mojolicious.plugins.helpers import ExceptionInfo
from mojolicious.renderer import RenderOptions

HOME = Path(__file__).parent / 'support' / 'full_app'


@pytest.fixture(scope='module')
def server():
    app = App()

    @app.get('/teapot')
    async def teapot(ctx):
        raise HTTPError(418)

    @app.get('/exception-format')
    async def exception_format(ctx):
        ctx.exception_format = 'json'
        raise ValueError('JSON error')

    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestRenderer:
    def test_renderer(self, tmp_path: Path):
        (tmp_path / 'views').mkdir()
        (tmp_path / 'views' / 'multi.txt.jinja').write_text('Text {{ name }}')
        (tmp_path / 'views' / 'multi.html.jinja').write_text('HTML {{ name }}')
        (tmp_path / 'views' / 'other.html.unknown').write_text('Unknown')
        app = App(home=tmp_path)

        class Engine:
            async def render(self, ctx, options):
                return f'Custom engine {options.format}'

        app.renderer.add_engine('custom', Engine())

        @app.get('/multi')
        async def multi(ctx):
            fmt = ctx.req.query.get('format')
            engine = ctx.req.query.get('engine')
            await ctx.render(view='multi', format=fmt, engine=engine, name='Mojolicious', maybe=True)

        @app.get('/custom')
        async def custom(ctx):
            await ctx.render(engine='custom')

        @app.get('/yaml')
        async def yaml(ctx):
            await ctx.render(yaml={'hello': 'world'})

        @app.get('/unknown')
        async def unknown(ctx):
            assert await ctx.render(view='other', maybe=True) is False
            assert await ctx.render(inline='x', engine='missing', maybe=True) is False
            assert await ctx.render(engine='missing', maybe=True) is False
            await ctx.render(text='ok')
            assert await ctx.render(text='again') is False

        with app.test_ua() as t:
            t.get_ok('/multi?format=txt').body_is('Text Mojolicious').type_is('text/plain; charset=utf-8')
            t.get_ok('/multi?format=html&engine=jinja').body_is('HTML Mojolicious')
            t.get_ok('/multi?engine=nothing').status_is(404)
            t.get_ok('/custom').body_is('Custom engine None')
            t.get_ok('/yaml').body_is('hello: world\n').type_is('text/yaml; charset=utf-8')
            t.get_ok('/unknown').body_is('ok')

    def test_gzip_quality(self):
        app = App()

        @app.get('/')
        async def index(ctx):
            await ctx.render(text='a' * 2000)

        with app.test_ua() as t:
            t.get_ok('/', headers={'Accept-Encoding': 'gzip;q=0, identity'}).header_exists_not('Content-Encoding')
            t.get_ok('/', headers={'Accept-Encoding': 'deflate, GZIP;q=0.5'}).header_is('Content-Encoding', 'gzip')
            # Malformed quality values are ignored
            t.get_ok('/', headers={'Accept-Encoding': 'gzip;q=.'}).status_is(200).header_is('Content-Encoding', 'gzip')
            t.get_ok('/', headers={'Accept-Encoding': 'gzip;q=1.2.3'}).status_is(200)

    def test_gzip_already_encoded(self):
        app = App()
        content = os.urandom(5000)

        @app.get('/')
        async def index(ctx):
            ctx.res.set('Content-Encoding', 'gzip')
            await ctx.render(data=gzip.compress(content))

        with app.test_ua() as t:
            t.get_ok('/', headers={'Accept-Encoding': 'gzip'}).status_is(200).header_is('Content-Encoding', 'gzip')
            t.header_is('Vary', 'Accept-Encoding').body_is(content)

    def test_include_localizes_stash(self):
        app = App(home=HOME)
        ctx = app.new_mock_context()
        ctx.stash['active'] = 'outer'
        assert asyncio.run(ctx.include('partials/menu', active='home')) == '<nav class="home">Menu</nav>\n'
        assert ctx.stash['active'] == 'outer'
        asyncio.run(ctx.render_to_string('partials/menu', active='temporary'))
        assert ctx.stash == {'active': 'outer'}


class TestTemplates:
    def test_helpers_layouts_and_escaping(self, tmp_path: Path):
        views = tmp_path / 'views'
        (views / 'layouts').mkdir(parents=True)
        (views / 'layouts' / 'green.html.jinja').write_text('<main class="green">{{ content.main }}</main>')
        (views / 'page.html.jinja').write_text(
            "{% set layout = 'green' %}"
            "<p>{{ greet(name) }}</p><h1>{{ title }}</h1>{{ tags.link_to('page', url_for('page'), class='nav') }}"
        )
        (views / 'page.json.jinja').write_text('{"name": "{{ name }}"}')
        (views / 'page.txt.jinja').write_text('{{ name }}')
        app = App(home=tmp_path)

        @app.helper
        def greet(ctx, name):
            return f'Hello {name}!'

        @app.helper
        def title(ctx):
            return 'Helper title'

        @app.get('/page', ext=['html', 'json', 'txt']).to(ext='html')
        async def page(ctx):
            await ctx.render(view='page', name='Tom & Jerry', title='Stash title')

        with app.test_ua() as t:
            t.get_ok('/page').status_is(200).text_is('main.green p', 'Hello Tom & Jerry!')
            t.text_is('h1', 'Stash title').attr_is('main a.nav', 'href', '/page').text_is('a.nav', '/page')
            assert '<p>Hello Tom &amp; Jerry!</p>' in t.body.decode()
            t.get_ok('/page.json').json_is({'name': 'Tom & Jerry'})
            t.get_ok('/page.txt').body_is('Tom & Jerry')

    def test_jinja_errors(self):
        app = App()
        ctx = app.new_mock_context()
        engine = app.renderer.engines['jinja']
        with pytest.raises(ValueError, match='inline template or a view path'):
            asyncio.run(engine.render(ctx, RenderOptions()))
        # Files outside of the view directories can't be rendered
        with pytest.raises(LookupError, match=r'outside\.html\.jinja" is outside of the view directories'):
            asyncio.run(engine.render(ctx, RenderOptions(view_path=Path('/outside.html.jinja'))))

    def test_jinja_reload(self, tmp_path: Path):
        (tmp_path / 'views').mkdir()
        view = tmp_path / 'views' / 'page.html.jinja'
        view.write_text('First')
        app = App(home=tmp_path, mode='production')
        ctx = app.new_mock_context()
        assert asyncio.run(ctx.render_to_string('page')) == 'First'

        # Changed views are only picked up in development mode
        view.write_text('Second')
        stat = view.stat()
        os.utime(view, (stat.st_atime, stat.st_mtime + 10))
        assert asyncio.run(ctx.render_to_string('page')) == 'First'
        app.mode = 'development'
        assert asyncio.run(ctx.render_to_string('page')) == 'Second'

    def test_new_views(self, tmp_path: Path):
        (tmp_path / 'views').mkdir()
        app = App(home=tmp_path, mode='production')
        ctx = app.new_mock_context()
        assert asyncio.run(ctx.render_to_string('new')) is None

        # Views added while the application is running are only found in development mode
        (tmp_path / 'views' / 'new.html.jinja').write_text('New')
        assert asyncio.run(ctx.render_to_string('new')) is None
        app.mode = 'development'
        assert asyncio.run(ctx.render_to_string('new')) == 'New'


class TestExceptions:
    def test_custom_exception_and_not_found_views(self, tmp_path: Path):
        (tmp_path / 'views').mkdir()
        (tmp_path / 'views' / 'exception.html.jinja').write_text('Custom exception: {{ exception }}')
        (tmp_path / 'views' / 'not_found.development.html.jinja').write_text('Custom not found')
        (tmp_path / 'views' / 'not_found.production.html.jinja').write_text('Production not found')
        (tmp_path / 'views' / 'exception.production.html.jinja').write_text('Production exception')
        app = App(home=tmp_path)

        @app.get('/boom')
        async def boom(ctx):
            raise ValueError('Boom')

        with app.test_ua() as t:
            app.exception_format = 'html'
            t.get_ok('/boom').status_is(500).body_is('Custom exception: Boom')
            t.get_ok('/missing').status_is(404).body_is('Custom not found')
            app.mode = 'production'
            t.get_ok('/boom').status_is(500).body_is('Production exception')
            t.get_ok('/missing').status_is(404).body_is('Production not found')
            app.exception_format = 'json'
            t.get_ok('/boom').status_is(500).json_is({'error': {'message': 'Internal Server Error'}})
            t.get_ok('/missing').status_is(404).json_is({'error': {'message': 'Not Found'}})
            app.exception_format = 'txt'
            t.get_ok('/boom').status_is(500).body_is('Internal Server Error')

    def test_exception_info(self):
        info = ExceptionInfo.from_exception(ValueError('No traceback'))
        assert (info.message, info.frames, info.line, info.context) == ('ValueError: No traceback', [], None, [])
        try:
            raise KeyError('x')
        except KeyError as error:
            info = ExceptionInfo.from_exception(error)
        assert info.line is not None
        assert any("raise KeyError('x')" in code for _, code in info.context)

    def test_template_exceptions(self, tmp_path: Path):
        views = tmp_path / 'views'
        views.mkdir()
        (views / 'undefined.html.jinja').write_text('<p>\n{% if true %}\n{{ missing.name }}\n{% endif %}\n')
        (views / 'filter.html.jinja').write_text('a\nb\n{{ [1, "a"] | sum }}\n')
        (views / 'syntax.html.jinja').write_text('a\n{% if %}\n')
        (views / 'include.html.jinja').write_text('a\n\n{{ include("undefined") }}\n')
        (views / 'helper.html.jinja').write_text('a\n{{ broken() }}\n')
        app = App(home=tmp_path)

        @app.helper('broken')
        def broken(ctx):
            raise ValueError('Broken helper')

        @app.get('/view/:name')
        async def view(ctx):
            await ctx.render(view=ctx.stash['name'])

        @app.get('/inline')
        async def inline(ctx):
            await ctx.render(inline='a\n{{ 1 / 0 }}\nb\n')

        @app.get('/inline_syntax')
        async def inline_syntax(ctx):
            await ctx.render(inline='a\nb\n{% if %}\n')

        with app.test_ua() as t:
            app.exception_format = 'html'
            for path, line, code in [
                ('/view/undefined', '3', '{{ missing.name }}'),
                ('/view/filter', '3', '{{ [1, "a"] | sum }}'),
                ('/view/syntax', '2', '{% if %}'),
                ('/view/include', '3', '{{ missing.name }}'),
                ('/inline', '2', '{{ 1 / 0 }}'),
                ('/inline_syntax', '3', '{% if %}'),
            ]:
                t.get_ok(path).status_is(500).text_is('.important .line-number', line)
                t.text_is('.important .language-django', code)
            # The helper is more interesting than the template
            t.get_ok('/view/helper').status_is(500).text_like('.important .language-python', 'Broken helper')
            assert 'helper.html.jinja<span>:2</span>' in t.run(t.res.text())

    def test_http_error_404_renders_not_found(self, tmp_path: Path):
        (tmp_path / 'views').mkdir()
        (tmp_path / 'views' / 'not_found.html.jinja').write_text('Custom not found')
        app = App(home=tmp_path)

        @app.get('/user/:id')
        async def user(ctx):
            raise HTTPError(404)

        with app.test_ua() as t:
            t.get_ok('/user/1').status_is(404).body_is('Not Found')
            app.exception_format = 'html'
            t.get_ok('/user/1').status_is(404).body_is('Custom not found')

    def test_status_and_format(self, t):
        t.get_ok('/teapot').status_is(418).body_like("I'm a Teapot")
        t.get_ok('/exception-format').status_is(500).json_is('JSON error', '/error/message')
        t.json_is('ValueError', '/error/name')


class TestFiles:
    def test_send_file(self, tmp_path: Path):
        (tmp_path / 'files').mkdir()
        (tmp_path / 'files' / 'report.txt').write_text('Report')
        (tmp_path / 'secret.txt').write_text('Secret')
        app = App(home=tmp_path)

        @app.get('/files/*name')
        async def files(ctx):
            await ctx.send_file(ctx.stash['name'], directory=ctx.home / 'files')

        @app.get('/download')
        async def download(ctx):
            await ctx.send_file(ctx.home / 'files' / 'report.txt', download='Bericht über 2026.txt')

        @app.get('/query')
        async def query(ctx):
            await ctx.send_file(ctx.req.query['name'], directory=ctx.home / 'files')

        with app.test_ua() as t:
            t.get_ok('/files/report.txt').status_is(200).body_is('Report').header_exists_not('Content-Disposition')
            t.get_ok('/query?name=report.txt').status_is(200).body_is('Report')
            t.get_ok('/query?name=../secret.txt').status_is(404)
            t.get_ok('/files/missing.txt').status_is(404)
            t.get_ok('/files/report%00.txt').status_is(404)
            t.get_ok('/download').status_is(200).body_is('Report')
            t.header_is(
                'Content-Disposition',
                'attachment; filename="Bericht _ber 2026.txt"; filename*=UTF-8\'\'Bericht%20%C3%BCber%202026.txt',
            )
