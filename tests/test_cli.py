"""Commands and application generators."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from mojolicious import App
from mojolicious.__main__ import main


@pytest.fixture
def app():
    app = App(detect_import=False)

    @app.get('/')
    async def index(ctx):
        await ctx.render(inline='<h1>Hello CLI!</h1><p class="a">One</p><p>Two <b>Three</b></p>')

    admin = app.under('/admin')
    admin.websocket('/ws').name('ws')

    @app.get('/json')
    async def data(ctx):
        await ctx.render(json={'name': 'Sara', 'roles': ['admin', 'ünicode'], 'id': 23})

    @app.get('/headers')
    async def headers(ctx):
        await ctx.render(text=str({name: ctx.req.get(name) for name in ('X-Test', 'Invalid')}))

    @app.cli.command('custom', description='Custom command')
    def custom(app, args):
        print(f'Custom: {args}')

    return app


def test_command_list(app, capsys):
    app.start('--help')
    output = capsys.readouterr().out
    assert 'Commands:' in output
    for name in ('custom', 'eval', 'get', 'routes', 'server', 'version'):
        assert f'  {name} ' in output


def test_custom_command(app, capsys):
    app.start('custom', 'a', 'b')
    assert capsys.readouterr().out == "Custom: ['a', 'b']\n"


def test_unknown_command(app, capsys):
    with pytest.raises(SystemExit):
        app.start('missing')
    assert 'Unknown command "missing"' in capsys.readouterr().err


def test_routes(app, capsys):
    app.start('routes')
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ['/', 'GET', 'index']
    assert lines[1].split() == ['/admin', '*', 'admin']
    assert lines[2].split() == ['+/ws', '*', '(WebSocket)', 'ws']
    assert lines[3].split() == ['/json', 'GET', 'data']
    app.start('routes', '-v')
    assert capsys.readouterr().out.splitlines()[1].split()[-1] == '/admin'

    # Internal group names are not shown
    app.get('/user/<id:num>', ext=['json'])
    app.start('routes', '-v')
    assert capsys.readouterr().out.splitlines()[-1].split()[-1] == r'/user/([0-9]+)/?\.(json)$'


def test_eval(app, capsys):
    app.start('eval', '-v', 'x = 21\nx * 2')
    assert capsys.readouterr().out == '42\n'
    app.start('eval', '-v', 'import asyncio\nawait asyncio.sleep(0, result=app.mode)')
    assert capsys.readouterr().out == "'development'\n"


def test_get(app, capsys):
    app.start('get', '/')
    assert capsys.readouterr().out == '<h1>Hello CLI!</h1><p class="a">One</p><p>Two <b>Three</b></p>'
    app.start('get', '/', 'p')
    assert capsys.readouterr().out == '<p class="a">One</p>\n<p>Two <b>Three</b></p>\n'
    app.start('get', '/', 'p', 'text')
    assert capsys.readouterr().out == 'One\nTwo \n'
    app.start('get', '/', 'p', 'all')
    assert capsys.readouterr().out == 'One\nTwo Three\n'
    app.start('get', '/', 'p', 'attr', 'class')
    assert capsys.readouterr().out == 'a\n'


def test_get_headers(app, capsys):
    app.start('get', '-H', 'X-Test:  Hello World ', '-H', 'Invalid', '/headers')
    assert capsys.readouterr().out == "{'X-Test': 'Hello World', 'Invalid': None}"


def test_get_json_pointer(app, capsys):
    app.start('get', '/json', '/name')
    assert capsys.readouterr().out == 'Sara\n'
    app.start('get', '/json', '/roles')
    assert capsys.readouterr().out == '["admin", "ünicode"]\n'
    app.start('get', '/json', '/id')
    assert capsys.readouterr().out == '23\n'
    app.start('get', '/json', '/missing')
    assert capsys.readouterr().out == ''


def test_get_unknown_extractor(app, capsys):
    with pytest.raises(SystemExit):
        app.start('get', '/', 'p', 'html')
    assert 'unknown extractor "html"' in capsys.readouterr().err


def test_version(app, capsys):
    app.start('version')
    output = capsys.readouterr().out
    assert 'Mojolicious' in output
    assert 'uvicorn' in output


def test_command_hooks(app, capsys):
    app.hook('command:before')(lambda app, args: True if args == ['custom'] else None)
    app.start('custom')
    assert capsys.readouterr().out == ''


def test_detect_import(capsys):
    app = App()
    app.start('version')
    assert capsys.readouterr().out == ''


def test_generators(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main(['create-lite-app', 'lite.py'])
    main(['create-full-app'])
    main(['create-plugin', 'mojolicious-plugin-greeting'])
    main(['create-lite-app', 'lite.py'])
    assert '[exists] lite.py' in capsys.readouterr().err
    assert (tmp_path / 'lite.py').read_text().startswith('from mojolicious import App')
    # The generated application must not fetch URLs for clients
    assert 'ctx.ua' not in (tmp_path / 'lite.py').read_text()
    assert 'secrets = ["' in (tmp_path / 'config.toml').read_text()
    assert (tmp_path / 'controllers' / 'example.py').exists()
    assert 'MOJO_MODE=production python app.py server' in (tmp_path / 'README.md').read_text()
    assert (tmp_path / 'mojolicious-plugin-greeting' / 'src' / 'greeting' / '__init__.py').exists()
    assert 'packages = ["src/greeting"]' in (tmp_path / 'mojolicious-plugin-greeting' / 'pyproject.toml').read_text()
    compile((tmp_path / 'lite.py').read_text(), 'lite.py', 'exec')

    # The generated applications and plugins come with tests that need to pass
    command = [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'tests']
    for directory, env in ((tmp_path, {}), (tmp_path / 'mojolicious-plugin-greeting', {'PYTHONPATH': 'src'})):
        result = subprocess.run(command, cwd=directory, capture_output=True, text=True, env={**os.environ, **env})
        assert result.returncode == 0, result.stdout + result.stderr


def test_command_loading(tmp_path: Path, capsys):
    (tmp_path / 'cli').mkdir()
    (tmp_path / 'cli' / 'hello.py').write_text(
        "description = 'Say hello'\n\n\ndef run(app, args):\n    print(f'Hello {args}')\n"
    )
    app = App(home=tmp_path, detect_import=False)
    app.start('hello', 'world')
    assert capsys.readouterr().out == "Hello ['world']\n"
    app.start('--help')
    assert 'Say hello' in capsys.readouterr().out

    app.hook('command:init')(lambda app, args: True)
    app.start('hello')
    assert capsys.readouterr().out == ''


def test_get_verbose_and_absolute(capsys):
    backend = App()

    @backend.get('/')
    async def index(ctx):
        await ctx.render(text='Backend')

    app = App(detect_import=False)
    with backend.test_ua() as t:
        app.start('get', '-v', '-H', 'X-Test: yes', t.url + '/')
    captured = capsys.readouterr()
    assert captured.out == 'Backend'
    assert 'HTTP/1.1 200 OK' in captured.err


def test_mojolicious_get(app, capsys, monkeypatch):
    with app.test_ua() as t:
        main(['get', t.url + '/', 'h1', 'text'])
    assert capsys.readouterr().out == 'Hello CLI!\n'

    # URLs without a scheme default to HTTPS
    from mojolicious.cli import get

    urls = []

    async def request(method, url, *args):
        urls.append(url)
        return b'{}'

    monkeypatch.setattr(get, '_request', request)
    main(['get', 'mojolicious.org/foo'])
    assert urls == ['https://mojolicious.org/foo']


def test_mojolicious_command(capsys):
    main(['version'])
    assert capsys.readouterr().out.startswith('Mojolicious ')
    main([])
    assert 'create-full-app' in capsys.readouterr().out
