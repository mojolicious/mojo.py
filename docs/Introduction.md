
# Introduction

A quick example-driven introduction to the wonders of [mojo.py](README.md), most of what you'll learn here also applies
to full well-structured applications.

## Two Variants

There are two variants of mojo.py applications, both share the same features. Single file prototypes, like the ones in
this guide, and well-structured applications with controllers, models, views, and tests. The
[Growing](Growing.md) guide shows how to turn one into the other.

```python
from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(text='Hello World!')


app.start()
```

Every application is also an ASGI application, so you can use the built-in commands, or any ASGI server you like.

```
$ python app.py server
$ uvicorn app:app
```

## Installation

All you need is Python 3.12 (or newer).

```
$ pip install mojolicious
```

## Hello World

A simple Hello World application looks like this, save it to a file `app.py` and you're done.

```python
from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(text='Hello World!')


app.start()
```

Routes are decorators, the decorated function becomes the action that generates the response. It gets a context object
with everything related to the current request.

## Commands

Many different commands are automatically available from the command line.

```
$ python app.py server
Web application available at http://127.0.0.1:3000/

$ python app.py server -l http://*:8080
Web application available at http://127.0.0.1:8080/

$ python app.py get /
Hello World!

$ python app.py --help
...List of available commands with descriptions...
```

The `app.start()` call, which is usually the last statement in your application, starts the command line interface.
It does nothing if the file has been imported, like by an ASGI server or your tests.

## Reloading

Your application will automatically reload when files change during development, with the `--reload` option.

```
$ python app.py server --reload
```

## Routes

Routes are basically just fancy paths that can contain different kinds of placeholders. `ctx.req` contains everything
about the request, and `ctx.res` the response.

```python
@app.get('/foo')
async def foo(ctx):
    user_agent = ctx.req.get('User-Agent')
    await ctx.render(text=f'Request by {user_agent} reached {ctx.req.path}.')
```

## GET and POST Parameters

All `GET` and `POST` parameters sent with the request are accessible via `ctx.params()`.

```python
@app.get('/foo')
async def foo(ctx):
    params = await ctx.params()
    user = params.get('user', 'nobody')
    await ctx.render(text=f'Hello {user}.')
```

## Stash and Views

The `ctx.stash` dictionary is used to pass data to views, which use [Jinja2](https://jinja.palletsprojects.com). Extra
keyword arguments to `ctx.render()` are added to the stash.

```python
@app.get('/time')
async def time(ctx):
    await ctx.render(inline=TEMPLATE, now=datetime.now())


TEMPLATE = 'The time is {{ now.strftime("%H:%M") }}.'
```

## HTTP

`ctx.req` and `ctx.res` give you full access to all HTTP features and information.

```python
@app.get('/agent')
async def agent(ctx):
    host = ctx.req.get('Host')
    await ctx.res.status(200).type('text/plain').set('X-Bender', 'Bite my shiny metal ass!').send(f'Host: {host}')
```

## JSON

JSON is the most commonly used data-interchange format for web services, it can be sent and received easily.

```python
@app.put('/reverse')
async def reverse(ctx):
    data = await ctx.req.json()
    await ctx.render(json={'reversed': data['text'][::-1]})
```

## Built-in Exception and Not Found Pages

During development you will encounter these pages whenever you make a mistake, they are gorgeous and contain a lot of
valuable information that will aid you in debugging your application. In production mode they show a friendly error
message instead.

```python
@app.get('/boom')
async def boom(ctx):
    raise ValueError('Something went wrong!')
```

Raise `HTTPError` for errors with a specific status code, a `404` results in the same not found page as a route that
does not exist.

```python
from mojolicious import HTTPError


@app.get('/teapot')
async def teapot(ctx):
    raise HTTPError(418, 'I am a teapot')


@app.get('/article/:id')
async def article(ctx):
    if ctx.stash['id'] != '1':
        raise HTTPError(404)
    await ctx.render(text='The first article.')
```

You can also render exception and not found pages manually with `await ctx.exception(error)` and
`await ctx.not_found()`.

## Route Names

All routes can have a name, which is used to generate URLs and for templates. Decorated routes are automatically named
after their function, others use a name derived from the path.

```python
@app.get('/')
async def index(ctx):
    await ctx.render(inline='<a href="{{ url_for("hello") }}">Hello</a>')


@app.get('/hello').name('hello')
async def greeting(ctx):
    await ctx.render(text='Hello World!')
```

## Layouts

A layout is a view that wraps the content of another view, views select one with `{% set layout = 'default' %}`.

```python
@app.get('/with_layout')
async def with_layout(ctx):
    await ctx.render(inline=INLINE, inline_layout=LAYOUT, title='Green')


INLINE = '<h1>Hello World!</h1>'
LAYOUT = '<!DOCTYPE html><html><head><title>{{ title }}</title></head><body>{{ content.main }}</body></html>'
```

## Helpers

Helpers are little functions you can create and reuse in actions and views. They become methods of the context object.

```python
@app.helper
def whois(ctx):
    agent = ctx.req.get('User-Agent') or 'Anonymous'
    return f'{agent} ({ctx.req.ip})'


@app.get('/secret')
async def secret(ctx):
    await ctx.render(text=f'We know who you are {ctx.whois()}.')
```

Names with a dot, like `reply.shout`, create nested helpers that are called like `ctx.reply.shout()`.

## Plugins

Plugins are functions that extend your application, they get the application and options.

```python
from mojolicious.plugins import toml_config

app.plugin(toml_config)
app.secrets = app.config['secrets']
```

## Placeholders

Route placeholders allow capturing parts of a request path until a `/` or `.` separator occurs, the results are
available in the stash. Placeholders can be surrounded by `<` and `>` to separate them from the surrounding text.

```python
# /foo/test
# /foo/test123
@app.get('/foo/:bar')
async def bar(ctx):
    await ctx.render(text=f'Our :bar placeholder matched {ctx.stash["bar"]}')


# /testsomething/foo
# /test123something/foo
@app.get('/<:bar>something/foo')
async def something(ctx):
    await ctx.render(text=f'Our :bar placeholder matched {ctx.stash["bar"]}')
```

## Relaxed Placeholders

Relaxed placeholders allow matching of everything until a `/` occurs, similar to the regular expression `([^/]+)`.

```python
# /hello/test
# /hello/test.html
@app.get('/hello/#you')
async def hello(ctx):
    await ctx.render(text=f'Your name is {ctx.stash["you"]}.')
```

## Wildcard Placeholders

Wildcard placeholders allow matching absolutely everything, including `/` and `.`, similar to the regular expression
`(.*)`.

```python
# /hello/test
# /hello/test123
# /hello/test.123/test/123
@app.get('/hello/*you')
async def wildcard(ctx):
    await ctx.render(text=f'Your name is {ctx.stash["you"]}.')
```

## HTTP Methods

Routes can be restricted to specific request methods with different shortcuts, or a list of methods with `app.any()`.

```python
@app.get('/hello')
async def get_hello(ctx):
    await ctx.render(text='Hello World!')


@app.put('/hello')
async def put_hello(ctx):
    size = len(await ctx.req.buffer())
    await ctx.render(text=f'You uploaded {size} bytes to /hello.')


@app.any(['GET', 'POST', 'PATCH'], '/bye')
async def bye(ctx):
    await ctx.render(text='Bye World!')


@app.any('/whatever')
async def whatever(ctx):
    await ctx.render(text=f'You called /whatever with {ctx.req.method}.')
```

## Optional Placeholders

All placeholders require a value, but by assigning them default values you can make capturing optional.

```python
# /hello
# /hello/Sara
@app.get('/hello/:name').to(name='Sebastian', day='Monday')
async def optional(ctx):
    await ctx.render(text=f'My name is {ctx.stash["name"]} and it is {ctx.stash["day"]}.')
```

## Restrictive Placeholders

A very easy way to make placeholders more restrictive are alternatives, you just make a list of possible values, or
use a regular expression. Placeholder types can be registered with `app.router.add_type()` and reused.

```python
# /test
# /123
@app.any('/:foo', foo=['test', '123'])
async def restricted(ctx):
    await ctx.render(text=f'Our :foo placeholder matched {ctx.stash["foo"]}')


# /1
# /123
@app.any('/:bar', bar=r'\d+')
async def numeric(ctx):
    await ctx.render(text=f'Our :bar placeholder matched {ctx.stash["bar"]}')


# /user/23
@app.get('/user/<id:num>')
async def typed(ctx):
    await ctx.render(text=f'User {ctx.stash["id"]}')
```

## Nested Routes

Routes can be nested in tree structures to organize them more efficiently and to share path prefixes.

```python
foo = app.any('/foo')


@foo.get('/bar')
async def foo_bar(ctx):
    await ctx.render(text='Hello from /foo/bar.')


@foo.get('/baz')
async def foo_baz(ctx):
    await ctx.render(text='Hello from /foo/baz.')
```

## Under

Authentication and code shared between multiple routes can be realized easily with routes generated by `app.under()`.
All following routes are only evaluated if the under action returns a value other than `False`.

```python
async def auth(ctx):
    params = await ctx.params()
    if params.get('name') == 'Bender':
        return True
    await ctx.render(text="You're not Bender.", status=401)
    return False


admin = app.under('/admin').to(auth)


@admin.get('/dashboard')
async def dashboard(ctx):
    await ctx.render(text='Hi Bender.')
```

## Extensions

File extensions like `.html` and `.txt` can be detected with the `ext` constraint, the detected format is stored in
the stash and used for content negotiation.

```python
# /detect.html
# /detect.txt
@app.get('/detect', ext=['html', 'txt'])
async def detect(ctx):
    await ctx.respond_to(
        html={'inline': '<p>Detected HTML.</p>'},
        txt={'text': 'Detected text.'},
        any={'text': 'Unsupported format.', 'status': 204},
    )
```

## Static Files

Static files will be served automatically from the `public` directory of your application under the `/static` prefix.

```
$ mkdir public
$ echo 'Hello World!' > public/test.txt
$ curl http://127.0.0.1:3000/static/test.txt
```

## External Views

Views can also be stored in files in the `views` directory, they are named after their format and engine, like
`views/foo/bar.html.jinja`.

```python
@app.get('/external')
async def external(ctx):
    await ctx.render(view='foo/bar', name='Sebastian')
```

## Validation

Form parameters can be validated easily with checks and filters, while JSON documents are validated with JSON schemas.

```python
@app.post('/register')
async def register(ctx):
    v = await ctx.validation()
    v.required('user', 'trim').size(1, 20).like(r'^[a-z]+$')
    v.optional('age').num(0, 150)
    if v.has_error():
        return await ctx.render(json={'failed': v.failed}, status=400)
    await ctx.render(json=v.output)


@app.post('/api/user')
async def api_user(ctx):
    validate = ctx.schema({'type': 'object', 'properties': {'name': {'type': 'string'}}, 'required': ['name']})
    result = validate(await ctx.req.json())
    if not result.is_valid:
        return await ctx.render(json={'errors': [error.message for error in result.errors]}, status=400)
    await ctx.render(json={'ok': True})
```

## Home

You can use `app.home` to interact with the directory your application considers its home, it is a `pathlib.Path`.

```python
@app.get('/data')
async def data(ctx):
    text = (ctx.home / 'data' / 'important.txt').read_text()
    await ctx.render(text=text)
```

## Conditions

Conditions such as `headers` and `host` from the default conditions plugin allow even more powerful route
constructs.

```python
@app.get('/foo').requires('headers', {'Referer': r'example\.com'})
async def referer(ctx):
    await ctx.render(text='Hello example.com!')


@app.get('/').requires('host', r'mojolicious\.org')
async def mojo_host(ctx):
    await ctx.render(text='Hello Mojolicious!')
```

## Sessions

Cookie-based sessions just work out of the box, as soon as you start using them through `ctx.session`. Just be
aware that all session data gets serialized as JSON and stored client-side, with a cryptographic signature to prevent
tampering.

```python
@app.get('/counter')
async def counter(ctx):
    session = ctx.session
    session['counter'] = session.get('counter', 0) + 1
    await ctx.render(text=f'Counter: {session["counter"]}')
```

Note that you should use custom `app.secrets` to make signed cookies really tamper resistant.

## File Uploads

All files uploaded via `multipart/form-data` requests are available via `ctx.req.files()`.

```python
@app.post('/upload')
async def upload(ctx):
    async for file in ctx.req.files():
        # Never trust file names from clients, they could contain paths like "../../app.py"
        name = Path(file.filename).name
        await file.save(ctx.home / 'uploads' / name)
    await ctx.render(text='Thanks!')
```

## User-Agent

With `ctx.ua` there's a full featured HTTP and WebSocket user-agent built right in.

```python
@app.get('/headers')
async def headers(ctx):
    params = await ctx.params()
    url = params.get('url', 'https://mojolicious.org')
    res = await ctx.ua.get(url)
    await ctx.render(json=res.headers.to_dict())
```

## WebSockets

WebSocket applications have never been this simple before. Just accept the connection and iterate over the messages.

```python
@app.websocket('/echo')
async def echo(ctx):
    ws = await ctx.accept()
    async for message in ws:
        await ws.send(f'echo: {message}')
```

Use `ctx.accept(json=True)` to encode and decode all messages as JSON automatically.

## Server-Sent Events

Server-Sent Events are a simple way to push events to the browser.

```python
@app.get('/events')
async def events(ctx):
    for number in range(3):
        await ctx.write_sse(f'Event {number}')
        await asyncio.sleep(1)
    ctx.finish_sse()
```

## Modes

You can use the operating mode of your application to make decisions, it defaults to the value of the `MOJO_MODE`
environment variable or `development`.

```python
if app.mode == 'production':
    app.log.setLevel('INFO')
```

## Testing

Testing your application is as easy as creating a `tests` directory and filling it with normal
[pytest](https://pytest.org) tests. The test user-agent starts your application with a real web server.

```python
import pytest

from app import app


@pytest.fixture
def t():
    with app.test_ua() as t:
        yield t


def test_index(t):
    t.get_ok('/').status_is(200).body_like(r'Hello')
    t.post_ok('/search', form={'q': 'mojo'}).status_is(200).text_is('h1', 'Results').element_exists('#results')
    t.websocket_ok('/echo').send_ok('Hello').message_ok().message_is('echo: Hello').close_ok()
```

## More

You can continue with the [Routing](Routing.md), [Rendering](Rendering.md), and [User-Agent](User-Agent.md) guides
now, or take a look at the [Cheatsheet](Cheatsheet.md).
