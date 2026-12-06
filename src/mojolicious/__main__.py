"""The `mojolicious` command, to generate new applications and plugins, and to perform HTTP requests."""

import argparse
import asyncio
import re
import secrets
import sys
from pathlib import Path

from mojolicious.version import __version__

LITE_APP = '''from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(inline=INDEX, inline_layout=LAYOUT, title='Welcome')


@app.websocket('/heading')
async def heading(ctx):
    ws = await ctx.accept()
    await ws.send('Welcome to the Mojolicious real-time web framework!')


INDEX = """
<h1>Waiting...</h1>
<script>
  const ws = new WebSocket('{{ url_for('heading') }}');
  ws.onmessage = event => { document.querySelector('h1').textContent = event.data };
</script>
"""

LAYOUT = """<!DOCTYPE html>
<html>
  <head><title>{{ title }}</title></head>
  <body>{{ content.main }}</body>
</html>
"""

app.start()
'''

FULL_APP = {
    'app.py': """from mojolicious import App
from mojolicious.plugins import toml_config

app = App()
app.plugin(toml_config)
app.secrets = app.config['secrets']

app.get('/').to('example#welcome')

app.start()
""",
    'config.toml': """secrets = ["{secret}"]
""",
    'controllers/__init__.py': '',
    'controllers/example.py': '''async def welcome(ctx):
    """Render view "example/welcome.html.jinja" with layout "default"."""
    await ctx.render(msg='Welcome to the Mojolicious real-time web framework!')
''',
    'models/__init__.py': '',
    'views/layouts/default.html.jinja': """<!DOCTYPE html>
<html>
  <head>
    <title>Welcome</title>
    {{{{ tags.favicon() }}}}
  </head>
  <body>{{{{ content.main }}}}</body>
</html>
""",
    'views/example/welcome.html.jinja': """{{% set layout = 'default' %}}
<h2>{{{{ msg }}}}</h2>
<p>
  This page was generated from the view "views/example/welcome.html.jinja" and the layout
  "views/layouts/default.html.jinja", <a href="{{{{ url_for('/') }}}}">click here</a> to reload the page or
  <a href="{{{{ url_for_file('index.html') }}}}">here</a> to move forward to a static page.
</p>
""",
    'public/index.html': """<!DOCTYPE html>
<html>
  <head>
    <title>Welcome to the Mojolicious real-time web framework!</title>
  </head>
  <body>
    <h2>Welcome to the Mojolicious real-time web framework!</h2>
    This is the static document "public/index.html", <a href="/">click here</a> to get back to the start.
  </body>
</html>
""",
    'public/assets/.keep': '',
    'tests/test_example.py': """import pytest

from app import app


@pytest.fixture
def t():
    with app.test_ua() as t:
        yield t


def test_welcome(t):
    t.get_ok('/').status_is(200).text_like('h2', r'Mojolicious')
""",
    'pyproject.toml': """[project]
name = "{name}"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["mojolicious>={version}"]

[dependency-groups]
dev = ["pytest>=8"]

[tool.pytest.ini_options]
pythonpath = ["."]
""",
    'README.md': """# {name}

A [Mojolicious](https://mojolicious.github.io/mojo.py/) web application.

```
# Development server, restarts when files change
$ python app.py server --reload

# Tests
$ pytest

# Production server, without production mode error pages show stack traces and source code
$ MOJO_MODE=production python app.py server -l http://*:8080 --workers 4
```
""",
}

PLUGIN = {
    'src/{module}/__init__.py': '''"""A Mojolicious plugin."""

from mojolicious import App


def {module}(app: App, /) -> None:
    """Register the plugin."""

    @app.helper('{module}.greeting')
    def greeting(ctx, name: str) -> str:
        return f'Hello {{name}}!'
''',
    'tests/test_basic.py': """from mojolicious import App

from {module} import {module}


def test_greeting():
    app = App()
    app.plugin({module})

    @app.get('/')
    async def index(ctx):
        await ctx.render(text=ctx.{module}.greeting('Mojo'))

    with app.test_ua() as t:
        t.get_ok('/').status_is(200).body_is('Hello Mojo!')
""",
    'README.md': """# {name}

A plugin for the [Mojolicious](https://github.com/mojolicious) web framework.

```python
from {module} import {module}

app.plugin({module})
```
""",
    'pyproject.toml': """[project]
name = "{name}"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["mojolicious>={version}"]

[dependency-groups]
dev = ["pytest>=8"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/{module}"]
""",
}


def main(argv: list[str] | None = None) -> None:
    """Entry point for the `mojolicious` command."""
    argv = sys.argv[1:] if argv is None else argv
    # The get command has its own argument parser
    if argv[:1] == ['get']:
        from mojolicious.cli import get

        return asyncio.run(get.run(None, argv[1:]))

    parser = argparse.ArgumentParser(prog='mojolicious', description='The Mojolicious real-time web framework')
    commands = parser.add_subparsers(dest='command', metavar='COMMAND')
    lite = commands.add_parser('create-lite-app', help='Create a single file application')
    lite.add_argument('name', nargs='?', default='app.py', help='File name, defaults to "app.py"')
    commands.add_parser('create-full-app', help='Create a well-structured application in the current directory')
    plugin = commands.add_parser('create-plugin', help='Create a plugin in a new directory')
    plugin.add_argument('name', nargs='?', default='mojolicious-plugin-myplugin', help='Distribution name')
    commands.add_parser('get', help='Perform HTTP request', add_help=False)
    commands.add_parser('version', help='Show the version of Mojolicious')
    options = parser.parse_args(argv)

    match options.command:
        case 'create-lite-app':
            _create_file(Path(options.name), LITE_APP)
        case 'create-full-app':
            values = {'name': Path.cwd().name, 'secret': secrets.token_hex(16), 'version': __version__}
            for path, template in FULL_APP.items():
                _create_file(Path(path), template.format(**values))
        case 'create-plugin':
            module = re.sub(r'\W+', '_', options.name.removeprefix('mojolicious-plugin-')).strip('_') or 'myplugin'
            values = {'name': options.name, 'module': module, 'version': __version__}
            for path, template in PLUGIN.items():
                _create_file(Path(options.name) / path.format(**values), template.format(**values))
        case 'version':
            print(f'Mojolicious {__version__}')
        case _:
            parser.print_help()


def _create_file(path: Path, content: str) -> None:
    if path.exists():
        print(f'  [exists] {path}', file=sys.stderr)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    print(f'  [write] {path}', file=sys.stderr)


if __name__ == '__main__':
    main()
