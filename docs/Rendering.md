
# Rendering

Generating content with the Mojolicious renderer.

## Concepts

### Renderer

The renderer is a tiny black box turning stash data into actual responses, utilizing multiple template engines and
data encoding modules.

```
{'text': 'Hello.'}                 -> 200 OK, text/plain, 'Hello.'
{'json': {'x': 3}}                 -> 200 OK, application/json, '{"x":3}'
{'text': 'Oops.', 'status': 410}   -> 410 Gone, text/plain, 'Oops.'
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
await ctx.render(view='foo/bar', status=404, name='Mojolicious')
```

If an action does not render anything, the view for `controller/action` is rendered automatically. Everything before
the last slash will be interpreted as the subdirectory path in which to find the view, and a specific `format` and
`engine` can be chosen too.

```python
# views/foo/bar.txt.jinja
await ctx.render(view='foo/bar', format='txt')
```

If you're not sure in advance if a view actually exists, you can use `maybe=True` to try multiple alternatives.

```python
if not await ctx.render(view='localized/baz', maybe=True):
    await ctx.render(view='foo/bar')
```

### Rendering to Strings

Sometimes you might want to use the rendered result directly instead of generating a response, for example, to send
emails. All extra keyword arguments are only available as stash values during this render operation.

```python
html = await ctx.render_to_string('mail/welcome', name='Sara')
text = await ctx.render_to_string('mail/welcome', format='txt', name='Sara')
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
await ctx.render(inline='{{ name }} is a {{ description }}.', name='Mojolicious')
```

### Static Files

Static files are served automatically from the `public` directory under the `/static` prefix, with support for
`Range` requests, `ETag` and `Last-Modified`. The prefix can be changed with `app.static.prefix`, and URLs for static
files are generated with `url_for_file()`, which always uses the current prefix.

```html+jinja
<link rel="stylesheet" href="{{ url_for_file('css/app.css') }}">
```

You can also send a file manually.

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

In `development` mode all assets are served with a `Cache-Control: no-cache` header, so browsers always see the latest
version. Mojolicious has no special support for frontend frameworks, the `public/assets` directory is simply reserved
for assets created by bundlers like [Vite](https://vite.dev) ahead of time. A Vite configuration (`vite.config.js`)
could look like this.

```js
import {fileURLToPath} from 'node:url';

const isDev = process.env.MOJO_MODE === 'development';

export default {
  // Mojolicious already serves the "public" directory
  publicDir: false,
  build: {
    outDir: fileURLToPath(new URL('public/assets', import.meta.url)),
    rollupOptions: {
      output: {
        entryFileNames: isDev ? '[name].development.js' : '[name].[hash].js',
        assetFileNames: isDev ? '[name].development.[ext]' : '[name].[hash].[ext]'
      }
    }
  }

  // Add your own plugins and entry point here
};
```

During development you can run your bundler in watch mode next to `python app.py server --reload`, so it rebuilds
assets whenever their sources change. For production you just run the bundler once before deploying your application,
with `MOJO_MODE` set accordingly.

### Content Negotiation

For resources with different representations and that require truly RESTful content negotiation you can use
`ctx.respond_to()`, which considers the `Accept` header and the extension detected by the route. Representations can
be render options, or functions for representations that are too complex to fit into a single render call. And if no
viable representation could be found, the `any` fallback will be used, or an empty `204` response rendered
automatically.

```python
await ctx.respond_to(
    json={'json': {'hello': 'world'}},
    html=lambda ctx: ctx.render(view='hello'),
    any={'text': 'Unsupported representation.', 'status': 406},
)
```

For even more advanced negotiation logic you can also use `ctx.accepts()`, which returns the detected formats sorted
by preference, optionally limited to a list of allowed formats.

```python
# Prefer JSON
if (formats := ctx.accepts(['html', 'json'])) is not None and formats[0] == 'json':
    return await ctx.render(json={'hello': 'world'})
```

### Exception and Not Found Pages

By default, exceptions are rendered as HTML, with very detailed debug pages in development mode. The format can be
changed to `json` or `txt` with `app.exception_format` or `ctx.exception_format`. Custom pages can be provided with
the views `exception.html.jinja`, `not_found.html.jinja`, and mode specific variants like
`exception.production.html.jinja`. The exception is available as `exception` in the stash.

```python
app.exception_format = 'json'
```

The `render:before` hook makes even more advanced customizations possible, by allowing you to intercept and modify the
render options.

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

The layout can also be selected with the `layout` option of `render()`.

### Template Inheritance

If you prefer the template inheritance you know from Jinja, that works just as well as layouts. The Jinja tags
`{% extends %}` and `{% block %}` allow you to build skeleton views with named blocks that child views can override,
with names relative to the view directories.

```html+jinja
{# views/first.html.jinja #}
<!DOCTYPE html>
<html>
  <head><title>Hello</title></head>
  <body>{% block content %}Hello World!{% endblock %}</body>
</html>
```

```html+jinja
{# views/second.html.jinja #}
{% extends 'first.html.jinja' %}
{% block content %}Hello Mojo!{% endblock %}
```

### Content Blocks

Content sections for layouts can be filled with `ctx.content_for()` and a Jinja `call` block.

```html+jinja
{% call content_for('head') %}<link rel="stylesheet" href="/static/app.css">{% endcall %}
```

### Partial Views

You can break up bigger views into smaller, more manageable chunks. These partial views can also be shared with other
views. You can name partial views however you like, but a leading underscore is a commonly used naming convention.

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
actions and views. Names with a dot create nested helpers, which is a good way to organize them into namespaces as your
application grows. Helpers can also be redefined, but this should only be done very carefully to avoid conflicts.

Helpers that return HTML need to return `Markup`, otherwise their results get escaped in views, which prevents XSS
attacks. `Markup.format()` escapes all arguments.

```python
from mojolicious import Markup


@app.helper
def bold(ctx, text):
    return Markup('<b>{}</b>').format(text)
```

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
| `csrf_token()` | Masked CSRF token for the current session, also accepted in an `X-CSRF-Token` header |
| `current_route()` | Name of the current route |
| `exception(error)` | Render an exception response |
| `include(view, format=None, variant=None, layout=None, engine=None, **stash)` | Render a partial view |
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

To build HTML forms more efficiently you can use tag helpers like `tags.form_for()`, which automatically selects a
request method for you if a route name is provided. And since most browsers only allow forms to be submitted with `GET`
and `POST`, but not request methods like `PUT` or `DELETE`, they are spoofed with a `_method` query parameter.

```html+jinja
{% call tags.form_for('login') %}
  {{ tags.csrf_field() }}
  {{ tags.label_for('user', 'Name') }} {{ tags.text_field('user') }}
  {{ tags.submit_button('Login') }}
{% endcall %}
```

The flash and `ctx.redirect_to()` are often used together to prevent double form submission, allowing users to receive
a confirmation message that will vanish if they decide to reload the page they've been redirected to.

```python
@app.post('/update').name('update')
async def update(ctx):
    ctx.flash['message'] = 'Settings saved.'
    await ctx.redirect_to('settings')
```

### Form Validation

You can use `ctx.validation()` to validate `GET` and `POST` parameters submitted to your application. All unknown fields
will be ignored by default, so you have to decide which should be `required()` or `optional()` before you can perform
checks on their values. Every check is performed right away, so you can use the results immediately to build more
advanced validation logic with methods like `is_valid()` and `error()`.

```python
@app.post('/login').name('login')
async def login(ctx):
    v = await ctx.validation()
    v.csrf_protect()
    v.required('user', 'trim').size(1, 20)
    if v.has_error():
        return await ctx.render(view='login', status=400)
    ctx.session['user'] = v.get('user')
    await ctx.redirect_to('index')
```

Form elements generated with tag helpers automatically remember their previous values and add the class
`field-with-error` for fields that failed validation, and their labels, to make styling with CSS easier.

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

For Ajax requests and the like, you can also generate a token directly with `csrf_token()`, and then pass it along with
the `X-CSRF-Token` request header. The token is masked with a fresh random value every time, so its value changes with
every response, even though it stays bound to the same session. This protects against BREACH attacks, which could
otherwise recover a static token from compressed responses.

```html+jinja
<meta name="csrf-token" content="{{ csrf_token() }}">
<script>
  const token = document.querySelector('meta[name="csrf-token"]').content;
  fetch('/transfer', {method: 'POST', headers: {'X-CSRF-Token': token}});
</script>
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

Without a `Content-Length` header the web server uses chunked transfer encoding automatically. A common use would be
to send the `head` section of an HTML document to the browser in advance and speed up preloading of referenced images
and stylesheets.

### Server-Sent Events

```python
await ctx.write_sse('Hello World!')
await ctx.write_sse('Hello again!', type='greeting', id='23')
await ctx.write_sse(comment='Keep the connection alive')
ctx.finish_sse()
```

Functions registered with `ctx.on_finish()` get called once the response has been sent or the client has
disconnected.

```python
@ctx.on_finish
def cleanup():
    ctx.log.debug('Client is gone')
```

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
template gets rendered. It has `trim_blocks`, `lstrip_blocks`, and `keep_trailing_newline` enabled, unlike the Jinja
defaults, so block tags don't leave empty lines behind. You can turn them off again, or change the template syntax.

```python
env = app.renderer.engines['jinja'].env
env.trim_blocks = False
env.lstrip_blocks = False
```

### Helper Plugins

Some helpers might be useful enough for you to share them between multiple applications, plugins make that very
simple.

```python
from mojolicious import Markup


def bold_plugin(app, /):
    @app.helper
    def bold(ctx, text):
        return Markup('<b>{}</b>').format(text)


app.plugin(bold_plugin)
```

A skeleton for a full plugin distribution can be generated with `mojolicious create-plugin`, and published to PyPI
like any other Python package.

```
$ mojolicious create-plugin mojolicious-plugin-bold
$ cd mojolicious-plugin-bold
$ uv build
$ uv publish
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
