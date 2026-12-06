"""Router, routes, conditions, and controllers (patterns are tested in test_pattern.py)."""

from pathlib import Path

import pytest

from mojolicious import App
from mojolicious.router import Plan, Route

HOME = Path(__file__).parent / 'support' / 'full_app'


@pytest.fixture(scope='module')
def server():
    app = App(home=HOME)
    app.router.namespaces = ['support.full_app.controllers']
    app.get('/missing-controller').to('missing#action')
    app.get('/missing-action').to('example#missing')
    app.get('/private-action').to('example#_private')
    app.get('/imported-action').to('example#basename')
    app.get('/firefox').requires(agent=r'Firefox').to(lambda ctx: ctx.render(text='Firefox'))
    with app.test_ua() as t:
        yield t


@pytest.fixture
def t(server):
    # One server per module for speed, but every test starts with a fresh session
    return server.reset_session()


class TestRouter:
    def test_routes(self):
        app = App()
        foo = app.any('/foo', lambda ctx: ctx.render(text='Function argument'))
        assert repr(foo) == "<Route '/foo'>"
        app.options('/opt').to(lambda ctx: ctx.render(text='Options'))
        app.patch('/patch').to(lambda ctx: ctx.render(text='Patch'))
        app.query('/query').to(lambda ctx: ctx.render(text='Query'))
        app.under('/nothing').get('/here').to(lambda ctx: ctx.render(text='Under without action'))
        nested = app.any('/nested')
        nested.get('/a').to(lambda ctx: ctx.render(text='A'))
        nested.get('/a/b').to(lambda ctx: ctx.render(text='B'))
        removed = app.get('/removed').to(lambda ctx: ctx.render(text='Removed'))
        removed.remove()
        assert removed.parent is None
        assert app.router.lookup('foo') is foo
        # Added after the first lookup
        bar = app.get('/bar').name('bar')
        assert app.router.lookup('bar') is bar
        assert app.router.lookup('missing') is None
        # Renamed and removed after the first lookup
        bar.name('baz')
        assert app.router.lookup('baz') is bar
        assert app.router.lookup('bar') is None
        bar.remove()
        assert app.router.lookup('baz') is None
        decorated = app.get('/decorated')
        assert app.router.lookup('decorated') is decorated

        # Decorated functions rename their route
        @decorated
        async def named_by_function(ctx): ...

        assert app.router.lookup('named_by_function') is decorated
        assert app.router.lookup('decorated') is None
        assert Plan().render() == ('', False)

        with app.test_ua() as t:
            t.get_ok('/foo').body_is('Function argument')
            t.options_ok('/opt').body_is('Options')
            t.patch_ok('/patch').body_is('Patch')
            t.query_ok('/query').body_is('Query')
            t.get_ok('/nothing/here').body_is('Under without action')
            t.get_ok('/nested/a/b').body_is('B')
            t.get_ok('/removed').status_is(404)

    def test_conditions(self):
        app = App()
        app.router.add_condition('never', lambda ctx, requirement: False)
        app.get('/never').requires(never=True).to(lambda ctx: ctx.render(text='Never'))
        with pytest.raises(LookupError, match='Condition "missing" does not exist'):
            app.get('/typo').requires(missing=True)
        # Detached routes can only be checked when they are reached
        detached = Route()
        detached.get('/missing').requires(missing=True).to(lambda ctx: ctx.render(text='Missing'))
        app.router.add_child(detached)
        app.get('/headers').requires(headers={'X-Test': r'^yes$', 'X-Other': 'a'}).to(
            lambda ctx: ctx.render(text='Headers')
        )

        with app.test_ua() as t:
            t.get_ok('/never').status_is(404)
            t.get_ok('/missing').status_is(500).body_like('Condition "missing" does not exist')
            t.get_ok('/headers', headers={'X-Test': 'yes', 'X-Other': 'abc'}).body_is('Headers')
            t.get_ok('/headers', headers={'X-Test': 'no', 'X-Other': 'abc'}).status_is(404)
            t.get_ok('/headers', headers={'X-Test': 'yes'}).status_is(404)

    def test_detached_routes(self):
        app = App()
        detached = Route()
        detached.get('/secret').requires(headers={'X-Admin': '^yes$'}).to(lambda ctx: ctx.render(text='Secret'))
        nested = detached.any('/nested')
        nested.get('/num/<id:num>').to(lambda ctx: ctx.render(text=ctx.stash['id']))
        app.router.add_child(detached)
        assert app.router.cache is None

        with app.test_ua() as t:
            t.get_ok('/secret', headers={'X-Admin': 'yes'}).body_is('Secret')
            t.get_ok('/secret').status_is(404)
            t.get_ok('/secret').status_is(404)
            t.get_ok('/nested/num/23').body_is('23')
            t.get_ok('/nested/num/abc').status_is(404)

    def test_broken_controller(self, tmp_path: Path, monkeypatch):
        (tmp_path / 'broken_controllers').mkdir()
        (tmp_path / 'broken_controllers' / 'broken.py').write_text('import missing_dependency_module\n')
        monkeypatch.syspath_prepend(str(tmp_path))
        app = App()
        app.router.namespaces = ['broken_controllers']
        app.get('/').to('broken#index')
        with app.test_ua() as t:
            t.get_ok('/').status_is(500).body_like("No module named 'missing_dependency_module'")

    def test_missing_controllers_and_actions(self, t):
        t.get_ok('/missing-controller').status_is(500).body_like('Controller "missing" does not exist')
        t.get_ok('/missing-action').status_is(500).body_like('Action "missing" does not exist')
        t.get_ok('/private-action').status_is(500).body_like('Action "_private" does not exist')
        t.get_ok('/imported-action').status_is(500).body_like('Action "basename" does not exist')

    def test_url_for_roundtrip(self):
        app = App()
        app.get('/♥/:name', lambda ctx: ctx.render(text=f'{ctx.stash["name"]} {ctx.url_for("current")}')).name('heart')
        with app.test_ua() as t:
            url = app.new_mock_context().url_for('heart', name='a?b#c 50%')
            t.get_ok(url).status_is(200).body_is(f'a?b#c 50% {url}')

    def test_agent_condition(self, t):
        t.get_ok('/firefox', headers={'User-Agent': 'Mozilla/5.0 Firefox/150.0'}).body_is('Firefox')
        t.get_ok('/firefox', headers={'User-Agent': 'curl/9.0'}).status_is(404)
