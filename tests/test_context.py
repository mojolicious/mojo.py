"""Request context: URLs, content negotiation, and mock contexts."""

import asyncio
from pathlib import Path

import pytest

from mojolicious import App
from mojolicious.renderer import UNSET

HOME = Path(__file__).parent / 'support' / 'full_app'


class TestContext:
    def test_basics(self):
        app = App(home=HOME)
        ctx = app.new_mock_context(headers=[('Accept', 'application/json, text/html'), ('Host', 'example.com')])
        assert ctx.accepts() == ['json', 'html']
        assert ctx.accepts(['html']) == ['html']
        assert ctx.accepts(['png']) is None
        assert ctx.home == HOME
        assert ctx.is_established is False
        assert ctx.url_for('https://mojolicious.org') == 'https://mojolicious.org'
        assert ctx.url_for_asset('https://cdn.example.com/a.js') == 'https://cdn.example.com/a.js'
        assert ctx.url_for_file('https://cdn.example.com/a.png') == 'https://cdn.example.com/a.png'
        assert ctx.url_for_file('a.png', absolute=True) == 'http://example.com/static/a.png'
        with pytest.raises(RuntimeError, match='not a WebSocket handshake'):
            asyncio.run(ctx.accept())
        with pytest.raises(LookupError, match='No current route'):
            ctx.url_for()
        with pytest.raises(LookupError, match='No route "missing"'):
            ctx.url_for('missing')
        with pytest.raises(LookupError, match='Nothing could be rendered'):
            asyncio.run(ctx.render(view='missing'))
        assert asyncio.run(ctx.render(view='missing', maybe=True)) is False
        assert repr(UNSET) == 'UNSET'

    def test_mock_context_response(self):
        ctx = App().new_mock_context()
        asyncio.run(ctx.render(text='Mock'))
        assert ctx.res.is_sent

    def test_respond_to_keeps_status(self):
        app = App()
        ctx = app.new_mock_context(headers=[('Accept', 'application/json')])
        asyncio.run(ctx.respond_to(json={'json': {'hello': 'world'}}))
        assert ctx.res.status_code == 200
        ctx = app.new_mock_context(headers=[('Accept', 'image/png')])
        asyncio.run(ctx.respond_to(json={'json': {'hello': 'world'}}))
        assert ctx.res.status_code == 204
