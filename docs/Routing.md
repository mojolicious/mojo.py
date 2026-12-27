
# Routing

This document contains a simple and fun introduction to the Mojolicious router and its underlying concepts.

## Concepts

### Dispatcher

The foundation of every web framework is a tiny black box connecting incoming requests with code generating the
appropriate response.

```
GET /user/show/1 -> await ctx.render(text='Daniel')
```

This black box is usually called a dispatcher. There are many implementations using different strategies to establish
these connections, but pretty much all are based around mapping the path part of the request URL to some kind of
response generator.

```
/user/show/2 -> await ctx.render(text='Isabell')
/user/show/3 -> await ctx.render(text='Sara')
/user/show/4 -> await ctx.render(text='Stefan')
```

While it is very well possible to make all these connections static, it is also rather inefficient. That's why regular
expressions are commonly used to make the dispatch process more dynamic.

```
re.compile(r'/user/show/(\d+)') -> await ctx.render(text=users[match.group(1)])
```

Modern dispatchers have pretty much everything HTTP has to offer at their disposal and can use many more variables than
just the request path, such as request method and headers like `Host`, `User-Agent`, and `Accept`.

```
GET /user/show/23 HTTP/1.1
Host: mojolicious.org
User-Agent: Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0
Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8
```

### Routes

Routes have been designed from the ground up to represent paths with placeholders. Extracted placeholder values are
stored in the stash, which is the center of every Mojolicious application.

```
/user/admin/23 -> /user/:role/:id -> {'role': 'admin', 'id': '23'}
```

Internally routes get compiled to regular expressions, so you can get the best of both worlds with a little bit of
experience. A trailing slash in the path is always optional.

```
/user/admin/23/ -> /user/:role/:id -> {'role': 'admin', 'id': '23'}
```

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

Standard placeholders match all characters except `/` and `.`, similar to the regular expression `([^/.]+)`.

```
/hello              -> /:name/hello -> None
/sebastian/23/hello -> /:name/hello -> None
/sebastian.23/hello -> /:name/hello -> None
/sebastian/hello    -> /:name/hello -> {'name': 'sebastian'}
/sebastian23/hello  -> /:name/hello -> {'name': 'sebastian23'}
/sebastian 23/hello -> /:name/hello -> {'name': 'sebastian 23'}
```

All placeholders can be surrounded by `<` and `>` to separate them from the surrounding text, the colon prefix is then
optional.

```
/sebastianhello -> /<:name>hello -> {'name': 'sebastian'}
/i♥mojolicious  -> /<one>♥<two>  -> {'one': 'i', 'two': 'mojolicious'}
```

Relaxed placeholders match all characters except `/`, similar to the regular expression `([^/]+)`. They can be
especially useful for manually matching file names with extensions.

```
/sebastian.23/hello -> /#name/hello     -> {'name': 'sebastian.23'}
/music/song.mp3     -> /music/#filename -> {'filename': 'song.mp3'}
```

Wildcard placeholders match absolutely everything, including `/` and `.`, similar to the regular expression `(.*)`.
They can be useful for manually matching entire file paths.

```
/sebastian/23/hello  -> /*name/hello     -> {'name': 'sebastian/23'}
/music/rock/song.mp3 -> /music/*filepath -> {'filepath': 'rock/song.mp3'}
```

## Basics

### Minimal Route

Routes are generated with the methods of `app`, or any other route, and every route is also a decorator.

```python
@app.get('/welcome')
async def welcome(ctx):
    await ctx.render(text='Hello there.')
```

All routes match in the same order in which they were defined, and matching stops as soon as a suitable route has been
found. A routing cache is used automatically to handle sudden traffic spikes more gracefully.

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
`foo/bar#baz` the function `baz` in `controllers.foo.bar`. Only public functions defined in the module itself can be
actions, names starting with `_` and imported functions are not.

```python
# controllers/foo.py
async def goodbye(ctx):
    await ctx.render(text='Goodbye!')
```

If an action does not render a response itself, the view `controller/action` will be rendered automatically.

### Stash

Default values for the stash can be passed to `to()` as keyword arguments, placeholder values are merged on top.
Application wide defaults can be set with `app.defaults`. Once dispatched, the whole stash content can be changed at
any time.

```python
@app.get('/bye').to(name='Mojolicious')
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

This for example, allows multiple views in different formats to share the same action code. An extension value can
also be passed to `ctx.url_for()`.

```python
# /foo/23.txt -> {'controller': 'foo', 'action': 'bar', 'id': '23', 'ext': 'txt'}
app.get('/foo/:id', ext=['txt', 'json']).to('foo#bar').name('baz')
```

```python
# Generate URL "/foo/24.json" for route "baz"
url = ctx.url_for('baz', id=24, ext='json')
```

### HTTP Methods

```python
app.get('/bye').to('foo#bye')
app.post('/bye').to('foo#bye')
app.any(['GET', 'POST'], '/whatever').to('foo#whatever')
app.any('/everything').to('foo#everything')
```

`HEAD` requests are handled by `GET` routes automatically, but content will not be sent with the response even if it
is present. And `POST` requests with a `_method` query parameter can pretend to be other request methods, which is
useful for HTML forms, since browsers only support `GET` and `POST`.

```python
# PUT /stuff
# POST /stuff?_method=PUT
app.put('/stuff').to('baz#stuff')
```

### WebSockets

WebSocket routes only match WebSocket handshakes, which are normal `GET` requests with some additional information.

```python
@app.websocket('/echo')
async def echo(ctx):
    ws = await ctx.accept()
    async for message in ws:
        await ws.send(message)
```

The connection gets established when the action accepts the handshake with `ctx.accept()`, which results in a `101`
response.

```
GET /echo HTTP/1.1
Host: mojolicious.org
Connection: Upgrade
Upgrade: websocket
Sec-WebSocket-Key: IDM3ODE4NDk2MjA1OTcxOQ==
Sec-WebSocket-Version: 13

HTTP/1.1 101 Switching Protocols
Connection: Upgrade
Upgrade: websocket
Sec-WebSocket-Accept: SWsp5N2iNxPbHlcOTIw8ERvyVPY=
```

Handshakes are denied if the action does not accept them, and `ctx.accept(protocols=['v2.chat', 'v1.chat'])` selects
the first subprotocol that has also been requested by the client, which is then available as `ws.protocol`. Iteration
ends once the connection has been closed, and the close code and reason are available afterwards.

```python
@app.websocket('/reverse')
async def reverse(ctx):
    ws = await ctx.accept()
    async for message in ws:
        await ws.send(message[::-1])
    ctx.log.debug(f'Closed with {ws.close_code} {ws.close_reason}')
```

### Named Routes

Naming your routes allows reverse URL generation with `ctx.url_for()`, placeholder values are keyword arguments. All
names are cached the first time one is used, so routes should not be added, renamed, or removed once your application
has started handling requests.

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
characters like `?`, `#`, or `%` are safe to use. Slashes are escaped too, except in the values of wildcard placeholders.

```python
# "/user/jan%2Fmarcus"
url = ctx.url_for('show_user', id='jan/marcus')
```

To check or get the name of the current route you can use the `current_route()` helper, which is very useful in code
shared by multiple routes.

```python
# Name for current route
name = ctx.current_route()

# Check route name in code shared by multiple routes
if ctx.current_route() == 'login':
    ctx.stash['button'] = 'green'
```

### Nested Routes

It is also possible to build tree structures from routes to remove repetitive code. A route with children can't match
on its own though, only the actual endpoints of these nested routes can.

```python
# GET /foo      -> {'controller': 'foo', 'action': 'index'}
# POST /foo/bar -> {'controller': 'foo', 'action': 'bar'}
# GET /foo/bar  -> None
foo = app.any('/foo').to('foo#')
foo.get('/').to('#index')
foo.post('/bar').to('#bar')
```

The stash is simply inherited from route to route and newer values override old ones.

```python
# /cats      -> {'controller': 'cats', 'action': 'index'}
# /cats/nyan -> {'controller': 'cats', 'action': 'nyan'}
# /cats/lol  -> {'controller': 'cats', 'action': 'default'}
cats = app.any('/cats').to('cats#default')
cats.get('/').to('#index')
cats.get('/nyan').to('#nyan')
cats.get('/lol')
```

With a few common prefixes you can also greatly improve the routing performance of applications with many routes,
because children are only tried if the prefix matched first.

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
conditions are included.

```python
# / (Origin: https://mojolicious.org)
app.get('/').requires(headers={'Origin': r'mojolicious\.org'}).to('foo#bar')

# / (Firefox)
app.get('/').requires(agent=r'Firefox').to('browser#firefox')

# https://docs.mojolicious.org/
app.get('/').requires(host=r'^docs\.mojolicious\.org$').to('docs#index')
```

Just be aware that conditions are too complex for the routing cache, which normally speeds up recurring requests, and
can therefore reduce performance. New conditions can be added with `app.router.add_condition()`, they are functions
that get the context and the value passed to `requires()`, and return `True` if the route should match. Conditions need
to be registered before routes use them, unknown conditions raise a `LookupError`.

```python
def has_cookie(ctx, name):
    return ctx.req.cookies.get(name) is not None


app.router.add_condition('cookie', has_cookie)
app.get('/welcome').requires(cookie='user').to('foo#welcome')
```

Use whatever request information you need, a condition to check query parameters can be useful for mock web
services.

```python
def query(ctx, values):
    return all(ctx.req.query.get(name) == value for name, value in values.items())


app.router.add_condition('query', query)

# /hello?to=world&test=1
app.get('/hello').requires(query={'test': '1', 'to': 'world'}).to('foo#bar')
```

Reusable conditions are best shipped as [plugins](Cookbook.md#plugins) that call `app.router.add_condition()`.

### Hooks

Hooks run at specific points during the request lifecycle, returning `True` from a `dispatch:before` or
`router:before` hook means the request has been handled. Unknown hook names raise a `ValueError`.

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
| `app:warmup` | `app` | Caches have been warmed up during startup, before `server:start` |
| `app:start` | `app` | Application startup, also `app.on_start` |
| `app:stop` | `app` | Application shutdown, also `app.on_stop` |
| `server:start` | `app` | A server has been started |
| `server:stop` | `app` | A server has been stopped |
| `command:before` | `app, args` | Before a command runs, return `True` to prevent it |
| `command:init` | `app, args` | After commands have been loaded |
| `command:after` | `app, args` | After a command has run |

Post-processing the response to add headers is a very common use.

```python
# Make sure static files are cached
@app.hook('static:before')
async def cache_static(ctx, path):
    ctx.res.set('Cache-Control', 'max-age=3600, must-revalidate')
```

For monitoring there is no need for hooks, exceptions are logged with `app.log`, a standard `logging.Logger`, so error
tracking services can just be integrated with a logging handler.

### Reusable Route Structures

Since routes are just objects, reusable route structures are just functions. A function generating routes for a whole
resource could look like this.

```python
def resource(parent, name):
    nested = parent.any(f'/{name}').to(f'{name}#')
    nested.get('/').to('#index')
    nested.get('/create').to('#create')
    nested.post('/').to('#store')
    nested.get('/:id').to('#show')
    nested.get('/:id/edit').to('#edit')
    nested.put('/:id').to('#update')
    nested.delete('/:id').to('#remove')
    return nested


# GET /users         -> {'controller': 'users', 'action': 'index'}
# GET /users/create  -> {'controller': 'users', 'action': 'create'}
# POST /users        -> {'controller': 'users', 'action': 'store'}
# GET /users/23      -> {'controller': 'users', 'action': 'show', 'id': '23'}
# GET /users/23/edit -> {'controller': 'users', 'action': 'edit', 'id': '23'}
# PUT /users/23      -> {'controller': 'users', 'action': 'update', 'id': '23'}
# DELETE /users/23   -> {'controller': 'users', 'action': 'remove', 'id': '23'}
resource(app, 'users')
```

### Catch-All Route

Since routes are matched in the order they were defined, a wildcard placeholder with a default value at the very end
matches every request that no other route could handle, which is great for custom not found pages.

```python
@app.any('/*whatever').to(whatever='')
async def catch_all(ctx):
    await ctx.render(text=f'Nothing to see at /{ctx.stash["whatever"]}.', status=404)
```

### Mount

Any ASGI application can be mounted into your application, including other Mojolicious applications, FastAPI, or Django.

```python
from mojolicious.plugins import mount

app.plugin(mount, app=blog, path='/blog')
app.plugin(mount, app=api, host=r'^api\.example\.com$')
```

Mounted applications are started and stopped together with your application, ASGI applications receive lifespan
events, and state they store during startup is available to all their requests. See the
[Cookbook](Cookbook.md#mounting-asgi-applications) for more recipes.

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
