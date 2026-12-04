
# Routing

This document contains a simple and fun introduction to the mojo.py router and its underlying concepts.

## Concepts

### Dispatcher

The foundation of every web framework is a tiny black box connecting incoming requests with code generating the
appropriate response. Modern dispatchers have pretty much everything HTTP has to offer at their disposal and can use
many more variables than just the request path, such as request method and headers like `Host` and `Accept`.

### Routes

Routes have been designed from the ground up to represent paths with placeholders. Extracted placeholder values are
stored in the stash, which is the center of every mojo.py application.

```
/user/admin/23 -> /user/:role/:id -> {'role': 'admin', 'id': '23'}
```

Internally routes get compiled to regular expressions, so you can get the best of both worlds with a little bit of
experience. A trailing slash in the path is always optional.

### Reversibility

One more huge advantage routes have over regular expressions is that they are easily reversible, extracted
placeholders can be turned back into a path at any time.

```
/sebastian -> /:name -> {'name': 'sebastian'}
{'name': 'sebastian'} -> /:name -> /sebastian
```

### Placeholders

| Placeholder | Matches | Example |
|---|---|---|
| `:name` | everything except `/` and `.` | `/hello/:name` |
| `#name` | everything except `/` | `/file/#name` |
| `*name` | everything | `/files/*path` |
| `<name>` | standard placeholder separated from surrounding text | `/<name>.html` |
| `<name:type>` | placeholder with a registered type | `/user/<id:num>` |

## Basics

### Minimal Route

Routes are generated with the methods of `app`, or any other route, and every route is also a decorator.

```python
@app.get('/welcome')
async def welcome(ctx):
    await ctx.render(text='Hello there.')
```

Actions can also be assigned with `to()`, either a function or a `controller#action` string.

```python
async def welcome(ctx):
    await ctx.render(text='Hello there.')


app.get('/welcome').to(welcome)
app.get('/goodbye').to('foo#goodbye')
```

### Controllers

`controller#action` strings refer to functions in modules from the namespaces in `app.router.namespaces`, which
defaults to `['controllers']`. So `foo#goodbye` calls the function `goodbye` in the module `controllers.foo`, and
`foo/bar#baz` the function `baz` in `controllers.foo.bar`.

```python
# controllers/foo.py
async def goodbye(ctx):
    await ctx.render(text='Goodbye!')
```

If an action does not render a response itself, the view `controller/action` will be rendered automatically.

### Stash

Default values for the stash can be passed to `to()` as keyword arguments, placeholder values are merged on top.
Application wide defaults can be set with `app.defaults`.

```python
@app.get('/bye').to(name='mojo.py')
async def bye(ctx):
    await ctx.render(text=f'Bye from {ctx.stash["name"]}.')
```

### Special Stash Values

The stash values `controller`, `action`, and `ext` are used by the router and renderer to select actions, views, and
formats, so don't use them for other data. In views, the names `ctx`, `stash`, `content`, and `view` are reserved for
special variables, so stash values with these names are only available through `stash`.

### Optional Placeholders

Placeholders with default values are optional.

```python
# /hello -> {'name': 'Sebastian'}
# /hello/Sara -> {'name': 'Sara'}
app.get('/hello/:name').to('foo#hello', name='Sebastian')
```

### Restrictive Placeholders

Constraints are keyword arguments to the route methods, they can be a list of alternatives or a regular expression.

```python
# /test, /123
app.get('/:foo', foo=['test', '123']).to('foo#bar')

# /1, /123
app.get('/:bar', bar=r'\d+').to('foo#baz')
```

### Placeholder Types

Types are named constraints that can be reused in many routes.

```python
app.router.add_type('futurama_name', ['bender', 'leela'])


# /user/bender
@app.get('/user/<name:futurama_name>')
async def futurama(ctx):
    await ctx.render(text=f'Hello {ctx.stash["name"]}')
```

The type `num` for numbers is already registered by default.

### Formats

File extensions can be detected with the `ext` constraint, extensions are only allowed for endpoints. With a default
value the extension becomes optional.

```python
# /foo.txt, /foo.json
app.get('/foo', ext=['txt', 'json']).to('foo#bar')

# /bar, /bar.html, /bar.json
app.get('/bar', ext=['html', 'json']).to('foo#baz', ext='html')
```

### HTTP Methods

```python
app.get('/bye').to('foo#bye')
app.post('/bye').to('foo#bye')
app.any(['GET', 'POST'], '/whatever').to('foo#whatever')
app.any('/everything').to('foo#everything')
```

`HEAD` requests are handled by `GET` routes automatically, and `POST` requests with a `_method` query parameter can
pretend to be other request methods, which is useful for HTML forms.

### WebSockets

WebSocket routes only match WebSocket handshakes.

```python
@app.websocket('/echo')
async def echo(ctx):
    ws = await ctx.accept()
    async for message in ws:
        await ws.send(message)
```

Handshakes are denied if the action does not accept them, and `ctx.accept(protocol='chat')` selects one of the
subprotocols the client requested. Instead of iterating over messages, you can also register event listeners, the
connection stays open until it is closed.

```python
@app.websocket('/reverse')
async def reverse(ctx):
    ws = await ctx.accept()
    ws.on('message', lambda message: ws.send(message[::-1]))
```

### Named Routes

Naming your routes allows reverse URL generation with `ctx.url_for()`, placeholder values are keyword arguments.

```python
@app.get('/user/:id').name('show_user')
async def show_user(ctx):
    url = ctx.url_for('show_user', id=23)
    absolute = ctx.url_for('show_user', id=24, absolute=True)
    with_query = ctx.url_for('current', query={'page': 2})
    await ctx.render(text=f'{url} {absolute} {with_query}')
```

Decorated routes are named after their function automatically, all other routes get a default name derived from their
path, like `foo_bar` for `/foo/bar`. The name `current` is reserved for the current route.

Paths can contain any Unicode characters, and generated URLs are escaped automatically, so placeholder values with
characters like `?`, `#`, or `%` are safe to use.

### Nested Routes

```python
foo = app.any('/foo').to('foo#')
foo.get('/').to('#index')
foo.post('/bar').to('#bar')
```

### Under

Under routes have their own intermediate action, which can prevent all nested routes from being reached by returning
`False`.

```python
async def auth(ctx):
    if ctx.req.get('X-Bender') is None:
        await ctx.render(text="You're not Bender.", status=401)
        return False
    return True


bender = app.under('/bender').to(auth)
bender.get('/').to('bender#index')
```

### Conditions

Conditions are checked during routing, they can access the whole request. The `agent`, `headers`, and `host`
conditions are included, and new ones can be added with `app.router.add_condition()`. Note that conditions disable the routing cache.

```python
def has_cookie(ctx, name):
    return ctx.req.cookies.get(name) is not None


app.router.add_condition('cookie', has_cookie)
app.get('/welcome').requires('cookie', 'user').to('foo#welcome')
```

Reusable conditions are best shipped as [plugins](Cookbook.md#plugins) that call `app.router.add_condition()`.

### Hooks

Hooks run at specific points during the request lifecycle, returning `True` from a `dispatch:before` or
`router:before` hook means the request has been handled.

```python
@app.hook('dispatch:before')
async def maintenance(ctx):
    if ctx.config.get('maintenance'):
        await ctx.render(text='Down for maintenance!', status=503)
        return True
```

| Hook | Arguments | Description |
|---|---|---|
| `dispatch:before` | `ctx` | Before static files and router, return `True` to handle the request |
| `static:before` | `ctx, path` | Before a static file is served, return `True` to prevent it |
| `router:before` | `ctx` | Before the router, return `True` to handle the request |
| `render:before` | `ctx, options` | Before content is rendered, options can be modified |
| `send:before` | `ctx, body` | Before the response is sent, return a value to replace the body |
| `app:start` | `app` | Application startup, also `app.on_start` |
| `app:stop` | `app` | Application shutdown, also `app.on_stop` |
| `server:start` | `app` | A server has been started |
| `server:stop` | `app` | A server has been stopped |
| `command:before` | `app, args` | Before a command runs, return `True` to prevent it |
| `command:init` | `app, args` | After commands have been loaded |
| `command:after` | `app, args` | After a command has run |

### Catch-All Route

Since routes are matched in the order they were defined, a wildcard placeholder with a default value at the very end
matches every request that no other route could handle, which is great for custom not found pages.

```python
@app.any('/*whatever').to(whatever='')
async def catch_all(ctx):
    await ctx.render(text=f'Nothing to see at /{ctx.stash["whatever"]}.', status=404)
```

### Mount

Any ASGI application can be mounted into your application, including other mojo.py applications, FastAPI, or Django.

```python
from mojolicious.plugins import mount

app.plugin(mount, app=blog, path='/blog')
app.plugin(mount, app=api, host=r'^api\.example\.com$')
```

### Introspection

The `routes` command can be used to list all available routes together with names and the compiled regular
expressions.

```
$ python app.py routes -v
/foo         *     foo   /foo
  +/:name    POST  name  /([^/.]+)
```

## More

You can continue with the [Rendering](Rendering.md) guide now.
