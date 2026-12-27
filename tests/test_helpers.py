"""Helpers, tag helpers, and hooks."""

import ast
import asyncio
import inspect
import threading
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import pytest

from mojolicious import App, Markup, UserAgent, context
from mojolicious.hooks import Hooks
from mojolicious.response import CookieOptions, ServerResponse

HOME = Path(__file__).parent / 'support' / 'full_app'


@pytest.fixture(scope='module')
def server():
    app = App()
    app.models.events = []

    @app.hook('app:warmup')
    def warmup(app):
        app.models.events.append('warmup')

    @app.get('/timing')
    async def timing(ctx):
        ctx.timing.begin('test')
        elapsed = ctx.timing.elapsed('test')
        ctx.timing.server_timing('test', 'Test', 0.0015)
        ctx.timing.server_timing('miss')
        none = ctx.timing.elapsed('none')
        await ctx.render(json={'elapsed': elapsed is not None, 'none': none, 'rps': ctx.timing.rps(0.5)})

    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestHelpers:
    def test_nested_and_decorated(self):
        app = App()
        app.helper('my.double')(lambda ctx, value: value * 2)
        app.helper('my.triple')(lambda ctx, value: value * 3)
        app.decorate_context('answer', property(lambda ctx: 42))
        ctx = app.new_mock_context()
        assert ctx.my.double(2) == 4
        assert ctx.my.triple(2) == 6
        assert ctx.answer == 42
        with pytest.raises(AttributeError):
            app.decorate_context('render', lambda ctx: None)
        with pytest.raises(ValueError):
            app.helper('a.b.c')(lambda ctx: None)

    def test_helpers(self):
        app = App()
        ctx = app.new_mock_context(headers=[('If-None-Match', '"abc"')])
        assert ctx.current_route() is None
        assert ctx.is_fresh(etag='abc') is True
        assert ctx.res.headers.get('ETag') == '"abc"'
        assert ctx.inspect({'a': 1}) == "{'a': 1}"

    def test_is_fresh_naive_datetime(self):
        # Naive values are local time, like when the "Last-Modified" header is generated from them
        modified = datetime(2026, 1, 1, 12, 0, 0)
        header = format_datetime(modified.astimezone(UTC), usegmt=True)
        ctx = App().new_mock_context(headers=[('If-Modified-Since', header)])
        assert ctx.is_fresh(last_modified=modified) is True
        assert ctx.res.headers.get('Last-Modified') == header
        assert ctx.is_fresh(last_modified=modified + timedelta(seconds=1)) is False

    def test_is_fresh_ignores_modified_since_with_none_match(self):
        # "If-None-Match" decides alone, even if there is no ETag to compare it with (RFC 9110)
        headers = [('If-None-Match', '"x"'), ('If-Modified-Since', 'Thu, 01 Jan 2099 00:00:00 GMT')]
        ctx = App().new_mock_context(headers=headers)
        assert ctx.is_fresh(last_modified=datetime(2020, 1, 1, tzinfo=UTC)) is False

    def test_timing(self, t):
        t.get_ok('/timing').json_is({'elapsed': True, 'none': None, 'rps': 2.0})
        assert t.res.headers.get_all('Server-Timing') == ['test;desc="Test";dur=1.5, miss']


class TestTagHelpers:
    def test_tag_helpers(self):
        app = App()
        app.post('/users/:id').name('update_user')
        app.delete('/users/:id').name('delete_user')
        ctx = app.new_mock_context(path='/?name=sri&agree=on')

        async def tags():
            return [
                await ctx.tags.text_field('name', class_='big'),
                await ctx.tags.check_box('agree'),
                await ctx.tags.form_for('update_user', 'x', values={'id': 1}),
                await ctx.tags.button_to('delete_user', 'Delete', values={'id': 1}),
                await ctx.tags.label_for('name', 'Name'),
                await ctx.tags.image('logo.png', alt='Logo'),
                await ctx.tags.favicon(),
                await ctx.tags.text_area('bio', 'Default'),
                ctx.tag('meta', name='description', content='Mojo'),
            ]

        assert asyncio.run(tags()) == [
            '<input class="big" type="text" name="name" value="sri">',
            '<input type="checkbox" value="on" name="agree" checked>',
            '<form method="POST" action="/users/1">x</form>',
            '<form method="POST" action="/users/1?_method=DELETE"><input type="submit" value="Delete"></form>',
            '<label for="name">Name</label>',
            '<img src="/static/logo.png" alt="Logo">',
            '<link rel="icon" href="/static/mojo/favicon.ico">',
            '<textarea name="bio">Default</textarea>',
            '<meta name="description" content="Mojo">',
        ]

    def test_label_for_field_with_error(self):
        ctx = App().new_mock_context()

        async def label():
            (await ctx.validation()).required('name')
            return await ctx.tags.label_for('name', 'Name', class_='big')

        assert asyncio.run(label()) == '<label class="big field-with-error" for="name">Name</label>'

    def test_more_tag_helpers(self):
        app = App(home=HOME)
        app.static.warmup()
        ctx = app.new_mock_context(path='/?color=red&pick=b')

        async def tags():
            return [
                await ctx.tags.asset('app.js'),
                await ctx.tags.asset('app.css'),
                await ctx.tags.asset('logo.png'),
                await ctx.tags.datetime_field('end'),
                await ctx.tags.file_field('avatar'),
                await ctx.tags.hidden_field('id', '23'),
                await ctx.tags.password_field('pass', value='secret'),
                await ctx.tags.radio_button('color', 'red'),
                await ctx.tags.radio_button('color', 'blue'),
                await ctx.tags.select_field('pick', {'Group': ['a', ('b', 'B')]}),
                await ctx.tags.style('app.css'),
                await ctx.tags.script('app.js'),
            ]

        assert asyncio.run(tags()) == [
            '<script src="/static/assets/app.development.js"></script>',
            '<link rel="stylesheet" href="/static/assets/app.css">',
            '<img src="/static/assets/logo.png">',
            '<input type="datetime-local" name="end">',
            '<input type="file" name="avatar">',
            '<input type="hidden" name="id" value="23">',
            '<input value="secret" type="password" name="pass">',
            '<input type="radio" value="red" name="color" checked>',
            '<input type="radio" value="blue" name="color">',
            '<select name="pick"><optgroup label="Group"><option value="a">a</option>'
            '<option value="b" selected>B</option></optgroup></select>',
            '<link rel="stylesheet" href="/static/app.css">',
            '<script src="/static/app.js"></script>',
        ]
        assert isinstance(ctx.tag('b', Markup('<i>x</i>')), Markup)


class TestHooks:
    def test_lifecycle(self):
        app = App()
        events: list[str] = []
        app.hook('server:start')(lambda app: events.append('server:start'))
        app.on_start(lambda app: events.append('app:start'))
        app.on_stop(lambda app: events.append('app:stop'))
        app.hook('server:stop')(lambda app: events.append('server:stop'))
        with app.test_ua():
            assert events == ['server:start', 'app:start']
        assert events == ['server:start', 'app:start', 'server:stop', 'app:stop']

    def test_lifecycle_errors(self):
        threads = threading.active_count()
        app = App()

        @app.on_start
        def start(app):
            raise RuntimeError('Database is down')

        # The test server reports startup errors right away, and does not leave its thread behind
        with pytest.raises(RuntimeError, match='Database is down'):
            app.test_ua()
        assert threading.active_count() == threads

        app = App()

        @app.on_stop
        def stop(app):
            raise RuntimeError('Database is gone')

        t = app.test_ua()
        t.get_ok('/').status_is(404)
        with pytest.raises(RuntimeError, match='Database is gone'):
            t.close()
        assert threading.active_count() == threads

    def test_render_and_send_hooks(self):
        app = App()

        @app.hook('render:before')
        def render_before(ctx, options):
            if options.text is not None:
                options.text += '!'

        @app.hook('send:before')
        def send_before(ctx, body):
            if ctx.req.path == '/replace':
                return b'Replaced'

        @app.get('/')
        async def index(ctx):
            await ctx.render(text='Hello')

        app.get('/replace').to(index)

        with app.test_ua() as t:
            t.get_ok('/').body_is('Hello!')
            t.get_ok('/replace').body_is('Replaced')

    def test_hook_chains(self):
        hooks = Hooks({'test'})
        calls: list[str] = []

        def one(*args: Any) -> None:
            calls.append('one')

        def two(*args: Any) -> None:
            calls.append('two')

        hooks.add_hook('test', one)
        hooks.add_hook('test', two)
        hooks.remove_hook('test', one)
        asyncio.run(hooks.run_hook('test'))
        hooks.remove_hook('test')
        asyncio.run(hooks.run_hook('test'))
        assert calls == ['two']

    def test_unknown_hooks(self):
        with pytest.raises(ValueError, match='Unknown hook "send:befor"'):
            App().hook('send:befor')(print)  # pyright: ignore[reportArgumentType]
        with pytest.raises(ValueError, match='Unknown hook "response"'):
            UserAgent().add_hook('response', lambda ua, options: None)  # pyright: ignore[reportCallIssue, reportArgumentType]

    def test_warmup_hook(self, t):
        assert t.app.models.events.count('warmup') == 1


def _declared_names(body: list[ast.stmt]) -> set[str]:
    names: set[str] = set()
    for stmt in body:
        if isinstance(stmt, ast.Assign):
            names.update(target.id for target in stmt.targets if isinstance(target, ast.Name))
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            names.add(stmt.target.id)
    return names


def test_typed_helpers_match_registered():
    """The helper signatures declared for type checkers cover exactly the default helpers."""
    classes = {
        node.name: node for node in ast.walk(ast.parse(inspect.getsource(context))) if isinstance(node, ast.ClassDef)
    }
    type_checking = next(
        stmt
        for stmt in classes['Context'].body
        if isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Name) and stmt.test.id == 'TYPE_CHECKING'
    )
    ctx = App().new_mock_context()
    assert _declared_names(type_checking.body) == set(ctx.app.helpers)
    for stub, namespace in (('_TagHelpers', ctx.tags), ('_TimingHelpers', ctx.timing)):
        assert _declared_names(classes[stub].body) == {name for name in dir(namespace) if not name.startswith('_')}


def test_cookie_options_match_signature():
    """The typed cookie options stay in sync with the actual signature."""
    params = inspect.signature(ServerResponse.set_cookie).parameters.values()
    assert set(CookieOptions.__annotations__) == {p.name for p in params if p.kind == p.KEYWORD_ONLY}
