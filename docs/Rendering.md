
# Rendering

Generating content with the mojo.py renderer.

## Concepts

### Renderer

The renderer is a tiny black box turning stash data into actual responses, utilizing multiple template engines and
data encoding modules.

```
{'text': 'Hello.'}                 -> 200 OK, text/plain, 'Hello.'
{'json': {'x': 3}}                 -> 200 OK, application/json, '{"x":3}'
{'text': 'Oops.', 'status': '410'} -> 410 Gone, text/plain, 'Oops.'
```

Views can be automatically detected if enough information is provided by the developer or routes. View names are
expected to follow the `view.format+variant.engine` scheme, with `view` defaulting to `controller/action`, `format`
defaulting to `html` and `engine` to `jinja`.

```
{'controller': 'users', 'action': 'list'} -> 'users/list.html.jinja'
{'view': 'foo', 'format': 'txt'}          -> 'foo.txt.jinja'
{'view': 'foo', 'variant': 'phone'}       -> 'foo.html+phone.jinja'
```

### Templates

The default template engine is [Jinja2](https://jinja.palletsprojects.com) in async mode. Templates get all stash
values as variables, all helpers as functions (stash values take precedence), and a few special variables:

| Variable | Description |
|---|---|
| `url_for()`, `url_with()`, `url_for_file()`, `url_for_asset()` | Generate URLs |
| `include()`, `content_for()` | Partial views and content sections |
| `tags` | Tag helpers, like `tags.link_to()` |
| `content` | Content sections, like `content.main` for layouts |
| `ctx` | The context, for everything else, like `ctx.req` or `ctx.session` |
| `stash` | The whole stash |
| `view` | The render options |

```html+jinja
<h1>{{ title }}</h1>
{% for user in users %}
  <p>{{ tags.link_to('show_user', user.name, values={'id': user.id}, class='user') }}</p>
{% endfor %}
<a href="{{ url_for('index') }}">Home</a>
```

Markup formats like HTML and XML are escaped automatically, while views for other formats, like
`users/list.json.jinja` or `users/list.txt.jinja`, are not. Attributes can be passed to tag helpers as keyword
arguments, and while Python code has to use `class_`, templates can use `class` directly.

Async helpers are awaited automatically. The Jinja environment can be customized, for example to add filters.

```python
app.renderer.engines['jinja'].env.filters['shout'] = lambda value: value.upper() + '!'
```

## Basics

### Rendering Views

The renderer will always try to detect the right view, but you can also use the `view` option to render a specific
one. Everything starting with `views/` in your application home directory is a view.

```python
await ctx.render(view='foo/bar')
await ctx.render(view='foo/bar', status=404, name='mojo.py')
```

If an action does not render anything, the view for `controller/action` is rendered automatically.

### Rendering to Strings

```python
html = await ctx.render_to_string('foo/bar', name='mojo.py')
```

### View Variants

To make your application look great on many different devices you can use the `variant` option to choose between
different versions of the same view, it falls back to the view without a variant.

```python
variant = 'phone' if 'Mobile' in (ctx.req.get('User-Agent') or '') else None
await ctx.render(view='foo/bar', variant=variant)
```

### Inline Views

```python
await ctx.render(inline='The result is {{ 1 + 1 }}.')
```

### Text, JSON, YAML and Binary Data

```python
await ctx.render(text='Hello World!')
await ctx.render(json={'foo': [1, 2, 3]})
await ctx.render(json={'foo': 'bar'}, pretty=True)
await ctx.render(yaml={'foo': 'bar'})
await ctx.render(data=b'\x00\x01', format='bin')
```

### Status Code and Content Type

```python
await ctx.render(text='Oops.', status=500)
await ctx.render(text='<x>Hello</x>', format='xml')
ctx.res.type('application/xml')
```

The format is mapped to a content type with `app.mime`, which you can extend.

```python
app.mime.custom['md'] = 'text/markdown; charset=utf-8'
```

### Stash Data

Extra keyword arguments to `render()` are merged into the stash.

```python
ctx.stash['description'] = 'web framework'
await ctx.render(inline='{{ name }} is a {{ description }}.', name='mojo.py')
```

### Static Files

Static files are served automatically from the `public` directory under the `/static` prefix, with support for
`Range` requests, `ETag` and `Last-Modified`. You can also send a file manually.

```python
await ctx.send_file(ctx.home / 'files' / 'report.pdf')
```

Files can also be sent as downloads, and with `directory` paths from user input are safe to use, they can't leave that
directory and missing files result in a `404`.

```python
await ctx.send_file(ctx.home / 'files' / 'report.pdf', download='Report 2026.pdf')


@app.get('/uploads/*name')
async def uploads(ctx):
    await ctx.send_file(ctx.stash['name'], directory=ctx.home / 'uploads')
```

Your own conditional GET logic can use the `is_fresh` helper.

```python
if ctx.is_fresh(etag='abc321'):
    return await ctx.res.status(304).send()
```

### Static Assets

Assets with checksums in their file names, like `public/assets/app.ab1234cd.js`, are indexed automatically and can be
referenced by their short name. Assets named like `app.development.js` always take precedence over assets with
checksums, that way your bundler can just overwrite them during development, and you don't have to delete old assets
every time they are rebuilt with a different checksum.

```html+jinja
{{ tags.asset('app.js') }}
<img src="{{ url_for_asset('logo.png') }}">
```

### Content Negotiation

For resources with different representations and that require truly RESTful content negotiation you can use
`ctx.respond_to()`, which considers the `Accept` header and the format detected from the route.

```python
await ctx.respond_to(
    json={'json': {'hello': 'world'}},
    html=lambda ctx: ctx.render(view='hello'),
    any={'text': 'Unsupported representation.', 'status': 406},
)
```

### Exception and Not Found Pages

By default, exceptions are rendered as HTML, with very detailed debug pages in development mode. The format can be
changed to `json` or `txt` with `app.exception_format` or `ctx.exception_format`. Custom pages can be provided with
the views `exception.html.jinja`, `not_found.html.jinja`, and mode specific variants like
`exception.production.html.jinja`. The exception is available as `exception` in the stash.

```python
app.exception_format = 'json'
```

### Layouts

Most of the time you'll want to wrap your views in a layout, they are stored in `views/layouts`.

```html+jinja
{# views/foo/bar.html.jinja #}
{% set layout = 'mylayout' %}
Hello World!
```

```html+jinja
{# views/layouts/mylayout.html.jinja #}
<!DOCTYPE html>
<html>
  <head><title>MyApp</title>{{ content.head }}</head>
  <body>{{ content.main }}</body>
</html>
```

The layout can also be selected with the `layout` option of `render()`. For more complex page structures all the
template inheritance features of Jinja work as well, like `{% extends 'base.html.jinja' %}`.

### Content Blocks

Content sections for layouts can be filled with `ctx.content_for()` and a Jinja `call` block.

```html+jinja
{% call content_for('head') %}<link rel="stylesheet" href="/static/app.css">{% endcall %}
```

### Partial Views

```html+jinja
{{ include('partials/menu', active='home') }}
```

All Jinja features like `{% include %}`, `{% extends %}`, and macros work as well, with names relative to the view
directories, like `{% include 'partials/menu.html.jinja' %}`.

### Reusable Template Blocks

Jinja macros are great for reusable snippets of markup, use `with context` when importing them, so they can use
helpers too.

```html+jinja
{# views/macros.html.jinja #}
{% macro user_card(user) %}
  <div class="user">{{ tags.link_to('show_user', user.name, values={'id': user.id}) }}</div>
{% endmacro %}
```

```html+jinja
{# views/users/list.html.jinja #}
{% import 'macros.html.jinja' as macros with context %}
{% for user in users %}
  {{ macros.user_card(user) }}
{% endfor %}
```

### Helpers

Helpers are functions that get the context as first argument, they are available as methods of the context in
actions and views. Names with a dot create nested helpers.

```python
@app.helper
def debug(ctx, value):
    ctx.log.debug(repr(value))
    return ''


@app.helper('reply.teapot')
async def teapot(ctx):
    await ctx.render(text="I'm a teapot", status=418)
```

| Helper | Description |
|---|---|
| `csrf_token()` | CSRF token for the current session |
| `current_route()` | Name of the current route |
| `exception(error)` | Render an exception response |
| `include(view, **stash)` | Render a partial view |
| `inspect(value)` | Pretty print a value |
| `is_fresh(etag=, last_modified=)` | Conditional GET |
| `not_found()` | Render a not found response |
| `proxy_get(url)`, `proxy_post(url)`, `proxy_request(method, url)` | Stream a response from another server |
| `signed_cookie(name)`, `set_signed_cookie(name, value)` | Cookies signed with the application secrets |
| `timing.begin(name)`, `timing.elapsed(name)`, `timing.rps(seconds)`, `timing.server_timing(metric)` | Timers and `Server-Timing` headers |

### Tag Helpers

Tag helpers generate HTML, attributes are keyword arguments. A trailing underscore is removed (`class_`), other
underscores become dashes (`aria_label`), and `data={...}` generates `data-*` attributes. Form field helpers fill in
submitted values and add the `field-with-error` class for fields that failed validation.

| Helper | Example |
|---|---|
| `asset` | `tags.asset('app.js')` |
| `button_to` | `tags.button_to('delete_user', 'Delete')` |
| `check_box` | `tags.check_box('agree', 'yes')` |
| `csrf_field` | `tags.csrf_field()` |
| `favicon` | `tags.favicon()` |
| `file_field` | `tags.file_field('avatar')` |
| `form_for` | `{% call tags.form_for('login') %}...{% endcall %}` |
| `hidden_field` | `tags.hidden_field('id', '23')` |
| `image` | `tags.image('logo.png', alt='Logo')` |
| `input` | `tags.input('name', type='text')` |
| `label_for` | `tags.label_for('name', 'Name')` |
| `link_to` | `tags.link_to('show_user', 'Sara', values={'id': 23})` |
| `password_field` | `tags.password_field('password')` |
| `radio_button` | `tags.radio_button('color', 'red')` |
| `script` | `tags.script('app.js')` |
| `select_field` | `tags.select_field('country', [('de', 'Germany'), ('us', 'USA')])` |
| `style` | `tags.style('app.css')` |
| `submit_button` | `tags.submit_button('Save')` |
| `tag_with_error` | `tags.tag_with_error('input', name='x')` |
| `text_area` | `tags.text_area('bio')` |
| `*_field` | `tags.email_field('email')`, `color`, `date`, `datetime`, `month`, `number`, `range`, `search`, `tel`, `text`, `time`, `url`, `week` |

`ctx.tag('div', 'Hello', class_='greeting')` generates any tag.

### Forms

```html+jinja
{% call tags.form_for('login') %}
  {{ tags.csrf_field() }}
  {{ tags.label_for('user', 'Name') }} {{ tags.text_field('user') }}
  {{ tags.submit_button('Login') }}
{% endcall %}
```

### Form Validation

```python
@app.post('/login').name('login')
async def login(ctx):
    v = await ctx.validation()
    v.csrf_protect()
    v.required('user', 'trim').size(1, 20)
    if v.has_error():
        return await ctx.render(view='login', status=400)
    session = ctx.session
    session['user'] = v.param('user')
    await ctx.redirect_to('index')
```

| Check | Description |
|---|---|
| `equal_to(name)` | Value needs to be equal to the value of another field |
| `in_(*choices)` | Value needs to be one of the choices |
| `like(regex)` | Value needs to match the regular expression |
| `num(min, max)` | Value needs to be an integer, optionally within a range |
| `size(min, max)` | Value length, or upload size, needs to be within the range |
| `upload()` | Value needs to be a file upload |

The filters `trim`, `not_empty`, and `comma_separated` can be used with `required()` and `optional()`.

### Cross-Site Request Forgery

CSRF is a very common attack on web applications that trick your logged in users to submit forms they did not intend
to send. All you have to do to protect your users is to add `tags.csrf_field()` to your forms, and validate the token
with `csrf_protect()`. The token is stored in the session.

```python
@app.post('/transfer')
async def transfer(ctx):
    v = await ctx.validation()
    if v.csrf_protect().has_error('csrf_token'):
        return await ctx.render(text='Bad CSRF token!', status=403)
    await ctx.render(text='Money transferred.')
```

### Adding Form Validation Checks

Checks get the validation object, the name of the field, the value, and additional arguments, and return `True` if
the value is valid. Filters get the value and return a new value.

```python
def palindrome(v, name, value):
    return value == value[::-1]


app.validator.add_check('palindrome', palindrome)
app.validator.add_filter('lower', lambda value: value.lower())


@app.post('/word')
async def word(ctx):
    v = await ctx.validation()
    v.required('word', 'trim', 'lower').check('palindrome')
    await ctx.render(text='Invalid word.' if v.has_error() else 'Valid word.')
```

## Advanced

### Custom Responses

```python
await ctx.res.status(200).type('text/plain').set('X-Custom', 'yes').send('Hello World!')
```

### Streaming

The response body can be an async iterable, which allows content to be streamed.

```python
async def chunks():
    for number in range(10):
        yield f'Chunk {number}\n'.encode()
        await asyncio.sleep(1)


await ctx.res.type('text/plain').send(chunks())
```

### Server-Sent Events

```python
await ctx.write_sse('Hello World!')
await ctx.write_sse('Hello again!', type='greeting', id='23')
await ctx.write_sse(comment='Keep the connection alive')
ctx.finish_sse()
```

The `finish` event of the context fires when the client disconnects.

### Post-Processing Responses

The `send:before` hook runs right before every response is sent, including static files, which makes it the right
place for headers that every response needs.

```python
@app.hook('send:before')
async def security_headers(ctx, body):
    ctx.res.set('X-Content-Type-Options', 'nosniff')
```

Returning a value from the hook replaces the response body.

### Compression

Dynamically generated content of at least 860 bytes is gzip compressed automatically if the client supports it. This
can be changed with `app.renderer.auto_compress` and `app.renderer.min_compress_size`.

### Customizing Jinja

The Jinja environment is available as `app.renderer.engines['jinja'].env`, and can be customized before the first
template gets rendered, for example to remove the whitespace around block tags, or to change the template syntax.

```python
env = app.renderer.engines['jinja'].env
env.trim_blocks = True
env.lstrip_blocks = True
```

### Plugins with Views and Static Files

Plugins can bring their own views and static files, by adding their directories to `app.renderer.view_paths` and
`app.static.public_paths`.

```python
from pathlib import Path


def admin_plugin(app, /):
    directory = Path(__file__).parent
    app.renderer.view_paths.append(directory / 'views')
    app.static.public_paths.append(directory / 'public')
```

### Adding Your Favorite Template System

Template engines are objects with an async `render(ctx, options)` method returning a string.

```python
class MarkdownEngine:
    async def render(self, ctx, options):
        source = options.inline if options.inline is not None else options.view_path.read_text()
        return markdown.markdown(source)


app.renderer.add_engine('md', MarkdownEngine())
```

## More

You can continue with the [User-Agent](User-Agent.md) guide now.
