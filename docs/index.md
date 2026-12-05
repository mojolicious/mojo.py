# Mojolicious

The [Mojolicious](https://mojolicious.org) real-time web framework for Python. Meticulously designed for
hypermedia-driven backend web services, built on [ASGI](https://asgi.readthedocs.io) and all the latest Python
features.

```{warning}
Mojolicious is currently **highly experimental**, APIs can still change without warning until the 1.0 release. Please
don't use it in production yet.
```

```
$ pip install mojolicious
```

```python
from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(text='I ♥ Mojo!')


app.start()
```

```
$ python app.py server
Web application available at http://127.0.0.1:3000/
```

```{toctree}
:caption: Basics
:maxdepth: 2

Introduction
```

```{toctree}
:caption: Guides
:maxdepth: 2

Routing
Rendering
User-Agent
Testing
Growing
Cookbook
FAQ
```

```{toctree}
:caption: Reference
:maxdepth: 2

Cheatsheet
api
changelog
Contributing
```
