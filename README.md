<p align="center">
  <a href="https://mojolicious.github.io/mojo.py/">
    <img src="https://github.com/mojolicious/mojo.py/blob/main/docs/images/logo.png?raw=true" style="margin: 0 auto;">
  </a>
</p>

[![](https://github.com/mojolicious/mojo.py/workflows/test/badge.svg)](https://github.com/mojolicious/mojo.py/actions)
[![Coverage Status](https://coveralls.io/repos/github/mojolicious/mojo.py/badge.svg?branch=main)](https://coveralls.io/github/mojolicious/mojo.py?branch=main)
[![PyPI](https://img.shields.io/pypi/v/mojolicious.svg)](https://pypi.org/project/mojolicious/)
[![Documentation](https://img.shields.io/badge/docs-mojolicious.github.io-blue)](https://mojolicious.github.io/mojo.py/)

> **Warning:** Mojolicious is currently **highly experimental**, APIs can still change without warning until the 1.0
> release. Please don't use it in production yet.

The [Mojolicious](https://mojolicious.org) real-time web framework for Python. Meticulously designed for hypermedia-driven
backend web services, built on [ASGI](https://asgi.readthedocs.io) and all the latest Python features. It is
installed from PyPI as `mojolicious`, and developed in the [mojo.py](https://github.com/mojolicious/mojo.py)
repository.

If you want to stay up to date on the [latest developments](https://github.com/mojolicious/mojo.py/blob/main/CHANGELOG.md)
join us on [IRC](https://web.libera.chat/#mojo).

## Features

* A **real-time web framework**, allowing you to easily grow single file prototypes into well-structured MVC web
  applications.
  * Powerful out of the box with RESTful routes, WebSockets, Server-Sent Events, plugins, commands, logging,
    [Jinja2](https://jinja.palletsprojects.com) templates, content negotiation, session management, form and JSON
    validation, testing framework, static file server and much more for you to discover.
* A powerful **web development toolkit**, that you can use for all kinds of applications, independently of the web
  framework.
  * HTTP and WebSocket client with support for HTTPS/WSS, cookies, redirects, urlencoded/multi-part forms, file
    uploads, JSON/YAML, HTML/XML, proxies and UNIX domain sockets.
  * HTML/XML parser with CSS selector support.
* Plays nice with the ecosystem: every application is an ASGI application, and any ASGI application can be mounted
  into yours.
* Fully typed, with very clean `async`/`await` based APIs.
* Only mature and widely used dependencies, hidden behind Mojolicious APIs wherever possible, for long term support and
  **backwards compatibility** once 1.0 has been released.

## Installation

All you need is Python 3.12 (or newer).

```
$ pip install mojolicious
```

## Getting Started

  These four lines are a whole web application.

```python
from mojolicious import App

app = App()

app.get('/', lambda ctx: ctx.render(text='I ♥ Mojo!'))

app.start()
```

  Use the built-in command system to start your web server.

```
$ python app.py server
Web application available at http://127.0.0.1:3000/
```

  Test it with any HTTP client you prefer.

```
$ curl http://127.0.0.1:3000/
I ♥ Mojo!
```

## Duct Tape for the Web

  Use all the latest Python and HTML features in convenient single file prototypes like this one, and grow them easily
  into well-structured **Model-View-Controller** web applications.

```python
from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(inline=TEMPLATE)


@app.websocket('/title')
async def title(ctx):
    ws = await ctx.accept()
    async for url in ws:
        res = await ctx.ua.get(url)
        html = await res.html()
        await ws.send(html.at('title').text())


TEMPLATE = """
<script>
  const ws = new WebSocket('{{ url_for('title') }}');
  ws.onmessage = event => { document.body.append(event.data) };
  ws.onopen    = event => { ws.send('https://mojolicious.org') };
</script>
"""

app.start()
```

## Want to know more?

Take a look at our excellent [documentation](https://mojolicious.github.io/mojo.py/)!

## Development

All commands for running the tests and checks are in the
[contributing guide](https://github.com/mojolicious/mojo.py/blob/main/docs/Contributing.md).

To make a release, remove the `.dev0` suffix from the version in `src/mojolicious/version.py`, replace `unreleased` with
the date in `CHANGELOG.md`, commit, then push the tag `vX.Y.Z`. GitHub Actions will publish the package to PyPI and
create the GitHub release. Afterwards, change the version to the next one with a `.dev0` suffix, and add an `unreleased`
section for it to `CHANGELOG.md`.
