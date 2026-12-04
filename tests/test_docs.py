"""The documentation is part of the API contract, so its examples are tested too."""

import ast
import asyncio
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from mojolicious import App, UserAgent

ROOT = Path(__file__).parent.parent
DOCS = [ROOT / 'README.md', *sorted((ROOT / 'docs').glob('*.md'))]
BLOCK_RE = re.compile(r'^```python\n(.*?)^```', re.DOTALL | re.MULTILINE)


def blocks(path: Path) -> list[str]:
    return BLOCK_RE.findall(path.read_text())


@pytest.mark.parametrize('path', DOCS, ids=lambda path: path.name)
def test_examples_compile(path: Path):
    for block in blocks(path):
        compile(block, str(path), 'exec', flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)


def app_from_docs(name: str, skip: tuple[str, ...] = ()) -> App:
    """Execute all examples of a guide that define routes for one application."""
    app = App()
    scope: dict[str, Any] = {'__name__': 'docs', 'app': app, 'datetime': datetime, 'asyncio': asyncio}
    for block in blocks(ROOT / 'docs' / name):
        if not re.search(r'\bapp\.', block) or any(text in block for text in skip):
            continue
        exec(block.replace('app = App()', ''), scope)
    return app


@pytest.fixture(scope='module')
def intro():
    app = app_from_docs('Introduction.md', skip=('toml_config', 'from app import', "app.mode == 'production'"))
    with app.test_ua() as t:
        yield t


@pytest.fixture(scope='module')
def routing():
    app = app_from_docs('Routing.md', skip=('mount',))
    with app.test_ua() as t:
        yield t


class TestIntroduction:
    @pytest.fixture
    def t(self, intro):
        return intro

    def test_hello_world(self, t):
        t.get_ok('/').status_is(200).body_is('Hello World!')

    def test_routes_and_params(self, t):
        t.get_ok('/foo', headers={'User-Agent': 'Test'}).body_is('Request by Test reached /foo.')
        t.get_ok('/time').body_like(r'^The time is \d\d:\d\d\.$')
        t.get_ok('/agent', headers={'Host': 'mojo'}).header_is('X-Bender', 'Bite my shiny metal ass!')
        t.body_is('Host: mojo')
        t.put_ok('/reverse', json={'text': 'olleh'}).json_is({'reversed': 'hello'})

    def test_errors(self, t):
        t.get_ok('/boom').status_is(500)
        t.get_ok('/teapot').status_is(418).body_like('I am a teapot')

    def test_names_layouts_helpers(self, t):
        t.get_ok('/hello').body_is('Hello World!')
        t.get_ok('/with_layout').text_is('title', 'Green').text_is('h1', 'Hello World!')
        t.get_ok('/secret', headers={'User-Agent': 'Bender'}).body_is('We know who you are Bender (127.0.0.1).')

    def test_placeholders(self, t):
        t.get_ok('/foo/test').body_is('Our :bar placeholder matched test')
        t.get_ok('/test123something/foo').body_is('Our :bar placeholder matched test123')
        t.get_ok('/hello/test.html').body_is('Your name is test.html.')
        t.get_ok('/hello').body_is('Hello World!')

    def test_methods(self, t):
        t.put_ok('/hello', body=b'12345').body_is('You uploaded 5 bytes to /hello.')
        t.patch_ok('/bye').body_is('Bye World!')
        t.delete_ok('/whatever').body_is('You called /whatever with DELETE.')

    def test_restrictive_and_nested(self, t):
        t.get_ok('/user/23').body_is('User 23')

    def test_under(self, t):
        t.get_ok('/admin/dashboard').status_is(401)
        t.get_ok('/admin/dashboard?name=Bender').body_is('Hi Bender.')

    def test_extensions(self, t):
        t.get_ok('/detect.txt').body_is('Detected text.')
        t.get_ok('/detect.html').body_is('<p>Detected HTML.</p>')

    def test_validation(self, t):
        t.post_ok('/register', form={'user': ' sri ', 'age': '42'}).json_is({'user': 'sri', 'age': '42'})
        t.post_ok('/register', form={'user': 'SRI'}).status_is(400).json_is(['user'], '/failed')
        t.post_ok('/api/user', json={'name': 'sri'}).json_is({'ok': True})
        t.post_ok('/api/user', json={}).status_is(400)

    def test_sessions_and_websockets(self, t):
        t.get_ok('/counter').body_is('Counter: 1')
        t.get_ok('/counter').body_is('Counter: 2')
        t.websocket_ok('/echo').send_ok('hi').message_ok().message_is('echo: hi').close_ok()


class TestRouting:
    @pytest.fixture
    def t(self, routing):
        return routing

    def test_examples(self, t):
        t.get_ok('/welcome').body_is('Hello there.')
        t.get_ok('/bye').body_is('Bye from mojo.py.')
        t.get_ok('/user/bender').body_is('Hello bender')
        t.get_ok('/user/23').body_like(r'^/user/23 http://127\.0\.0\.1:\d+/user/24 /user/23\?page=2$')
        t.websocket_ok('/echo').send_ok('hi').message_ok().message_is('hi').close_ok()
        t.get_ok('/bender').status_is(401)
        t.get_ok('/does/not/exist').status_is(404).body_is('Nothing to see at /does/not/exist.')


class TestRendering:
    def test_examples(self):
        app = app_from_docs('Rendering.md', skip=('download=',))
        app.get('/form', lambda ctx: ctx.render(inline='{{ tags.csrf_field() }}'))
        blocks = '<ul>\n  {% for i in [1] %}\n  <li>{{ i }}</li>\n  {% endfor %}\n</ul>'
        app.get('/blocks', lambda ctx: ctx.render(inline=blocks))
        with app.test_ua() as t:
            t.post_ok('/transfer').status_is(403).body_is('Bad CSRF token!')
            token = t.get_ok('/form').dom.at('input[name=csrf_token]').attr['value']
            t.post_ok('/transfer', form={'csrf_token': token}).status_is(200).body_is('Money transferred.')
            t.header_is('X-Content-Type-Options', 'nosniff')

            t.post_ok('/word', form={'word': ' Otto '}).body_is('Valid word.')
            t.post_ok('/word', form={'word': 'Mojo'}).body_is('Invalid word.')

            t.get_ok('/blocks').body_is('<ul>\n  <li>1</li>\n</ul>')


class TestGrowing:
    def test_prototype(self):
        app = app_from_docs('Growing.md', skip=('from models', 'from app import'))
        with app.test_ua() as t:
            t.get_ok('/protected').status_is(302).header_like('Location', r'/$')
            t.get_ok('/').status_is(200).element_exists('form input[name="user"]')
            t.post_ok('/', form={'user': 'sebastian', 'pass': 'wrong'}).status_is(200)
            t.post_ok('/', form={'user': 'sebastian', 'pass': 'secr3t'}).status_is(302)
            t.header_like('Location', r'/protected$')
            t.get_ok('/protected').status_is(200).text_is('b', 'Thanks for logging in.').text_like('a', r'Logout')
            t.get_ok('/protected').status_is(200).element_exists_not('b')
            t.get_ok('/logout').status_is(302)
            t.get_ok('/protected').status_is(302)


class TestCookbook:
    def test_recipes(self, capsys):
        app = app_from_docs('Cookbook.md', skip=('toml_config',))
        with app.test_ua() as t:
            t.get_ok('/secret').status_is(401).header_is('WWW-Authenticate', 'Basic')
            t.get_ok('/secret', auth='Bender:rocks').status_is(200).body_is('Hello Bender!')
            t.get_ok('/').status_is(200).body_is('Hello!')

            t.get_ok('/api/notes/1').status_is(404).json_is('Note not found', '/error')
            t.put_ok('/api/notes/1', json={'title': 'Mojo'}).status_is(200).json_is({'saved': '1'})
            t.get_ok('/api/notes/1').status_is(200).json_is({'title': 'Mojo'})
            t.delete_ok('/api/notes/1').status_is(204)
            t.get_ok('/api/notes/1').status_is(404)

            t.websocket_ok('/chat').send_ok('Hello!').message_ok().message_is('Hello!').close_ok()

            async def notify(message: str) -> str:
                async with UserAgent() as ua:
                    return await (await ua.post(t.url + '/notify', body=message)).text()

            t.get_sse_ok('/feed').status_is(200).type_is('text/event-stream')
            assert t.run(notify('First')) == 'Sent to 1 subscribers'
            t.sse_ok().sse_text_is('First').sse_finish_ok()
            # The feed action gets cancelled when the client disconnects, and removes its queue
            for _ in range(100):
                if (result := t.run(notify('Second'))) == 'Sent to 0 subscribers':
                    break
                time.sleep(0.01)
            assert result == 'Sent to 0 subscribers'
        assert app.new_mock_context().hello('Sara') == 'Hello Sara!'
        app.cli.run(['hello'])
        assert capsys.readouterr().out == 'Hello World!\n'
