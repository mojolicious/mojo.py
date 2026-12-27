"""The documentation is part of the API contract, so its examples are tested too."""

import ast
import asyncio
import contextlib
import doctest
import importlib
import io
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from mojolicious import App, UserAgent

from support.helpers import wait_for

ROOT = Path(__file__).parent.parent
DOCS = [ROOT / 'README.md', *sorted((ROOT / 'docs').glob('*.md'))]
SRC = ROOT / 'src'
MODULES = sorted((SRC / 'mojolicious').rglob('*.py'))
BLOCK_RE = re.compile(r'^```python\n(.*?)^```', re.DOTALL | re.MULTILINE)


def blocks(path: Path) -> list[str]:
    return BLOCK_RE.findall(path.read_text())


@pytest.mark.parametrize('path', DOCS, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_examples_compile(path: Path):
    for block in blocks(path):
        compile(block, str(path), 'exec', flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)


def docstrings(path: Path) -> list[str]:
    """All docstrings of a module, including the ones of attributes, which only exist in the source code."""
    nodes = [node.value for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.Expr)]
    return [node.value for node in nodes if isinstance(node, ast.Constant) and isinstance(node.value, str)]


@pytest.mark.parametrize('path', MODULES, ids=lambda path: path.relative_to(SRC).as_posix())
def test_inline_examples(path: Path):
    name = '.'.join(path.relative_to(SRC).with_suffix('').parts).removesuffix('.__init__')
    # Code without a file, so coverage does not look for one
    filename = f'<{name}>'
    for docstring in docstrings(path):
        examples = doctest.DocTestParser().get_examples(docstring)
        for example in examples:
            compile(example.source, filename, 'exec', flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

        # Only examples that show results are self-contained
        if not any(example.want for example in examples):
            continue
        app = App()
        scope = {**vars(importlib.import_module(name)), 'app': app}
        scope['ctx'] = app.new_mock_context(headers=[('Host', 'example.com')])
        for example in examples:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                exec(compile(example.source, filename, 'single'), scope)
            if example.want:
                assert output.getvalue() == example.want, example.source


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
    app = app_from_docs('Introduction.md', skip=('toml_config', 'from app import'))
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
        return intro.reset_session()

    def test_hello_world(self, t):
        t.get_ok('/').status_is(200).body_is('Hello World!')

    def test_routes_and_params(self, t):
        t.get_ok('/foo', headers={'User-Agent': 'Test'}).body_is('Request by Test reached /foo.')
        t.get_ok('/time').body_like(r'^The time is \d\d:\d\d\.$')
        t.get_ok('/agent', headers={'Host': 'mojo', 'User-Agent': 'Test'}).body_is('Request by Test reached mojo.')
        t.post_ok('/body', body=b'test').header_is('X-Bender', 'Bite my shiny metal ass!').body_is('test')
        t.put_ok('/reverse', json={'message': 'olleh'}).json_is({'message': 'hello'})

    def test_errors(self, t):
        t.get_ok('/missing').status_is(404)
        t.get_ok('/boom').status_is(500)
        t.get_ok('/teapot').status_is(418).body_like('I am a teapot')

    def test_names_layouts_helpers(self, t):
        t.get_ok('/hello').body_is('Hello World!')
        t.get_ok('/with_layout').text_is('title', 'Green').text_is('h1', 'Hello World!')
        t.get_ok('/secret', headers={'User-Agent': 'Bender'}).body_is('We know who you are Bender (127.0.0.1).')
        t.get_ok('/with_block').text_is('title', 'Sebastians frameworks').element_count_is('a', 2)
        t.attr_is('a:last-of-type', 'href', 'https://mojojs.org')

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
        t.get_ok('/crew/welcome').status_is(401).body_is("You're not Bender.")
        t.get_ok('/crew/welcome', headers={'X-Bender': '1'}).body_is('Hi Bender.')
        t.get_ok('/crew/lounge/dashboard', headers={'X-Bender': '1'}).status_is(401)
        t.get_ok('/crew/lounge/dashboard', headers={'X-Bender': '1', 'X-Awesome': '1'})
        t.body_is('Nothing to see here yet.')

    def test_extensions(self, t):
        t.get_ok('/detect.txt').body_is('Detected text.')
        t.get_ok('/detect.html').body_is('<p>Detected HTML.</p>')
        t.get_ok('/greeting').body_is('hello world')
        t.get_ok('/greeting.json').json_is({'hello': 'world'})
        t.get_ok('/negotiate', headers={'Accept': 'application/json'}).json_is({'hello': 'world'})
        t.get_ok('/negotiate', headers={'Accept': 'application/xml'}).type_is('application/xml')
        t.get_ok('/negotiate.xml').body_is('<hello>world</hello>')
        t.get_ok('/negotiate', headers={'Accept': 'image/png'}).status_is(204)

    def test_validation(self, t):
        t.post_ok('/register', form={'user': ' sri ', 'age': '42'}).json_is({'user': 'sri', 'age': '42'})
        t.post_ok('/register', form={'user': 'SRI'}).status_is(400).json_is(['user'], '/failed')
        t.post_ok('/api/user', json={'name': 'sri'}).json_is({'ok': True})
        t.post_ok('/api/user', json={}).status_is(400)

    def test_sessions_and_websockets(self, t):
        t.get_ok('/counter').body_is('Counter: 1')
        t.get_ok('/counter').body_is('Counter: 2')
        t.websocket_ok('/echo').send_ok('hi').message_ok().message_is('echo: hi').close_ok()
        t.websocket_ok('/json_echo', json=True).send_ok({'msg': 'hi'}).message_ok().message_is({'msg': 'echo: hi'})
        t.close_ok()
        t.get_ok('/json_echo_page').body_like(r"new WebSocket\('ws://127\.0\.0\.1:\d+/json_echo'\)")

    def test_more_examples(self, t):
        t.get_ok('/upload').element_exists('form[action="/upload"][method="POST"][enctype="multipart/form-data"]')
        t.element_exists('input[type=file][name=example]')
        t.get_ok('/browser', headers={'User-Agent': 'Firefox'}).body_like(r'cool browser')
        t.get_ok('/browser', headers={'User-Agent': 'Chrome'}).status_is(404)
        t.get_ok('/mode').body_is('Development!')


class TestRouting:
    @pytest.fixture
    def t(self, routing):
        return routing.reset_session()

    def test_examples(self, t):
        t.get_ok('/welcome').body_is('Hello there.')
        t.get_ok('/bye').body_is('Bye from Mojolicious.')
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
            assert token is not None
            t.post_ok('/transfer', form={'csrf_token': token}).status_is(200).body_is('Money transferred.')
            t.post_ok('/transfer', headers={'X-CSRF-Token': token}).status_is(200).body_is('Money transferred.')
            t.header_is('X-Content-Type-Options', 'nosniff')

            t.post_ok('/word', form={'word': ' Otto '}).body_is('Valid word.')
            t.post_ok('/word', form={'word': 'Mojo'}).body_is('Invalid word.')

            # The guide turns off the whitespace control that is enabled by default
            t.get_ok('/blocks').body_is('<ul>\n  \n  <li>1</li>\n  \n</ul>')


class TestGrowing:
    """The guide grows one application, so its files are written to disk and its own tests are run for every stage."""

    def files(self, section: str) -> dict[str, str]:
        files: dict[str, str] = {}
        for code in re.findall(r'^```[\w+]+\n(.*?)^```', section, re.DOTALL | re.MULTILINE):
            if match := re.fullmatch(r'(?:# |\{# )([\w/.]+\.\w+)(?: #\})?', code.splitlines()[0]):
                files[match.group(1)] = code
        return files

    def run_tests(self, directory: Path, files: dict[str, str]) -> None:
        for name, content in files.items():
            (directory / name).parent.mkdir(parents=True, exist_ok=True)
            (directory / name).write_text(content)
        command = [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'tests']
        result = subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr

    def test_stages(self, tmp_path: Path):
        text = (ROOT / 'docs' / 'Growing.md').read_text()
        prototype = text[text.index('## Prototype') : text.index('## Well-Structured Application')]
        structured = text[text.index('## Well-Structured Application') :]

        files = self.files(prototype)
        assert sorted(files) == ['app.py', 'models/users.py', 'pyproject.toml', 'tests/test_login.py']
        self.run_tests(tmp_path, files)

        files = self.files(structured)
        assert 'app.py' in files and 'controllers/login.py' in files
        self.run_tests(tmp_path, files)


class TestCookbook:
    def test_recipes(self, capsys):
        # Recipes for other frameworks and monitoring tools need packages that are not installed
        skip = ('toml_config', 'starlette', 'sentry', 'fastapi', 'flask')
        app = app_from_docs('Cookbook.md', skip=skip)
        with app.test_ua() as t:
            t.get_ok('/secret').status_is(401).header_is('WWW-Authenticate', 'Basic')
            t.get_ok('/secret').header_is('X-Powered-By', 'Mojolicious')
            t.get_ok('/secret', auth='Bender:rocks').status_is(200).body_is('Hello Bender!')
            t.get_ok('/').status_is(200).body_is('Hello!')
            t.get_ok('/whoami').status_is(200).body_is('Anonymous')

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
            wait_for(lambda: t.run(notify('Second')) == 'Sent to 0 subscribers', 'feed subscriber removed')
        assert app.new_mock_context().hello('Sara') == 'Hello Sara!'
        app.cli.run(['hello'])
        assert capsys.readouterr().out == 'Hello World!\n'
