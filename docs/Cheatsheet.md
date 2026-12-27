
# Cheatsheet

A quick overview of the most important Mojolicious classes, helpers, and hooks.

## Classes

### App

```python
from mojolicious import App

app = App(config=None, detect_import=True, exception_format='html', home=None, mode=None, secrets=None)

# Routes (all return routes, which are also decorators)
app.any(['GET', 'POST'], '/path', placeholder=r'\d+')
app.get('/path')
app.post('/path')
app.put('/path')
app.patch('/path')
app.delete('/path')
app.options('/path')
app.query('/path')
app.websocket('/path')
app.under('/path')

# Extensions
app.helper  # or app.helper('nested.name')
app.hook('dispatch:before')
app.on_start
app.on_stop
app.plugin(plugin, **options)
app.middleware(middleware, **options)
app.decorate_context('name', value)

# Components
app.cli
app.config
app.defaults
app.exception_format
app.home
app.log
app.max_request_size
app.mime
app.mode
app.models
app.mounts
app.renderer
app.router
app.secrets
app.session
app.static
app.ua
app.validator

# Testing and running
app.new_mock_context(method='GET', path='/', headers=None)
app.test_ua()
app.start()
```

### Route

```python
route = app.get('/user/:id', id=r'\d+')
route.to('controller#action', title='Default')
route.to(action_function)
route.name('show_user')
route.requires(host=r'example\.com')
route.under('/nested')
route.get('/child')
route.remove()
route.render({'id': 23})
route.suggested_method()
```

### Context

<!-- fmt:off -->
```python
ctx.app
ctx.config
ctx.content
ctx.exception_format
ctx.flash
ctx.home
ctx.log
ctx.models
ctx.plan
ctx.req
ctx.res
ctx.session
ctx.stash
ctx.ua
ctx.ws

ctx.accepts(['html', 'json'])
ws = await ctx.accept(json=False, protocols=None)
await ctx.content_for('head', '<meta>')
await ctx.params(not_empty=False)
await ctx.redirect_to('route_name', status=302, **values)
await ctx.render(text=None, json=..., yaml=..., data=None, inline=None, inline_layout=None, view=None, layout=None,
                 format=None, variant=None, engine=None, status=None, pretty=False, maybe=False, **stash)
await ctx.render_to_string('view', **stash)
await ctx.respond_to(json={'json': {}}, html=action, any={'status': 204})
await ctx.send_file(path, directory=None, download=None)
await ctx.validation()
await ctx.write_sse('Hello', type='message', id=None, comment=None)
ctx.finish_sse()
ctx.on_finish(fn)
ctx.schema(schema)
ctx.set_signed_cookie('name', 'value', path='/')
ctx.signed_cookie('name')
ctx.url_for('route_name', absolute=False, fragment=None, query=None, **values)
ctx.url_for_asset('app.js')
ctx.url_for_file('logo.png')
ctx.url_with('current', query={'page': 2})
```

### Request

```python
ctx.req.base_path
ctx.req.base_url
ctx.req.headers
ctx.req.ip
ctx.req.is_secure
ctx.req.is_websocket
ctx.req.method
ctx.req.path
ctx.req.protocol
ctx.req.query
ctx.req.request_id
ctx.req.url
ctx.req.userinfo
ctx.req.max_message_size
ctx.req.max_form_parts

ctx.req.get('Accept')
ctx.req.headers['Accept']
ctx.req.query['page']
ctx.req.cookies.get('name')
await ctx.req.buffer()
await ctx.req.text()
await ctx.req.json()
await ctx.req.yaml()
await ctx.req.html()
await ctx.req.xml()
await ctx.req.form()
await ctx.req.upload('name')
async for upload in ctx.req.files(): ...
async for chunk in ctx.req: ...
```
<!-- fmt:on -->

### Response

```python
ctx.res.status(201)
ctx.res.type('text/plain')
ctx.res.set('X-Header', 'value')
ctx.res.append('Vary', 'Accept')
ctx.res.length(100)
ctx.res.set_cookie('name', 'value', path='/', http_only=True, same_site='lax')
await ctx.res.send('Hello World!')
ctx.res.headers
ctx.res.headers['X-Header'] = 'value'
ctx.res.is_sent
ctx.res.status_code
```

## Helpers

| Helper | Description |
|---|---|
| `csrf_token()` | Masked CSRF token for the current session, also accepted in an `X-CSRF-Token` header |
| `current_route()` | Name of the current route |
| `exception(error)` | Render an exception response or close the WebSocket |
| `html_exception(error)`, `json_exception(error)`, `txt_exception(error)` | Exception responses in a specific format |
| `html_not_found()`, `json_not_found()`, `txt_not_found()` | Not found responses in a specific format |
| `include(view, **stash)` | Render a partial view |
| `inspect(value)` | Pretty print a value |
| `is_fresh(etag=, last_modified=)` | Conditional GET |
| `not_found()` | Render a not found response |
| `proxy_get(url)`, `proxy_post(url)`, `proxy_request(method, url)` | Stream a response from another server |
| `tag(name, content, **attrs)` | Generate an HTML tag |
| `signed_cookie(name)`, `set_signed_cookie(name, value)` | Cookies signed with the application secrets |
| `timing.begin(name)`, `timing.elapsed(name)`, `timing.rps(seconds)`, `timing.server_timing(metric)` | Timers and `Server-Timing` headers |
| `tags.*` | Tag helpers, see the [Rendering](Rendering.md) guide |

## Hooks

| Hook | Arguments | Description |
|---|---|---|
| `command:before` | `app, args` | Before a command runs |
| `command:init` | `app, args` | After commands have been loaded |
| `app:warmup` | `app` | Caches have been warmed up during startup |
| `server:start` | `app` | A server has been started |
| `app:start` | `app` | Application startup |
| `server:stop` | `app` | A server has been stopped |
| `command:after` | `app, args` | After a command has run |
| `app:stop` | `app` | Application shutdown |
| `dispatch:before` | `ctx` | Before static files and router |
| `static:before` | `ctx, path` | Before a static file is served |
| `router:before` | `ctx` | Before the router |
| `render:before` | `ctx, options` | Before content is rendered |
| `send:before` | `ctx, body` | Before the response is sent |

## Commands

| Command | Description |
|---|---|
| `python app.py server` | Start application with web server |
| `python app.py get` | Perform HTTP request against application, and extract data with CSS selectors or JSON Pointers |
| `python app.py routes` | Show available routes |
| `python app.py eval` | Run code against application |
| `python app.py repl` | Start a REPL for application |
| `python app.py version` | Show versions of available modules |
| `mojolicious create-lite-app` | Create a single file application |
| `mojolicious create-full-app` | Create a well-structured application |
| `mojolicious create-plugin` | Create a plugin |
| `mojolicious get` | Perform HTTP request, and extract data with CSS selectors or JSON Pointers |

## Environment Variables

| Variable | Description |
|---|---|
| `MOJO_MODE` | Operating mode, defaults to `development` |
| `MOJO_LOG_LEVEL` | Log level, defaults to `trace` in development mode and `info` otherwise |
| `MOJO_CONFIG` | Config file for the `toml_config`, `json_config`, and `yaml_config` plugins |
| `MOJO_SERVER_DEBUG` | Show everything the web server sends and receives on `STDERR` |
| `MOJO_CLIENT_DEBUG` | Show everything the user-agent sends and receives on `STDERR` |
