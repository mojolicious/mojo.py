
# Growing

Starting a single file prototype from scratch and growing it into a well-structured application.

## Concepts

### Model View Controller

MVC is a software architectural pattern for graphical user interface programming originating in Smalltalk-80, that
separates application logic, presentation, and input.

```
         +------------+    +-------+    +------+
Input -> | Controller | -> | Model | -> | View | -> Output
         +------------+    +-------+    +------+
```

In mojo.py, controllers are modules with action functions, views are Jinja templates, and models are whatever you
want them to be, stored in `app.models` and initialized during startup.

### REpresentational State Transfer

REST is a software architectural style for distributed hypermedia systems such as the web. When you open a URL like
`https://mojolicious.org/foo` in your browser, you are asking the web server for the HTML representation of the
`/foo` resource. The same resource can have many representations, like HTML for browsers and JSON for API clients,
which is what content negotiation with `ctx.respond_to()` is for.

```
+--------+                                 +--------+
|        | -> GET /foo ------------------> |        |
| Client |                                 | Server |
|        | <- 200 OK, HTML representation  |        |
+--------+                                 +--------+
```

Since HTTP is stateless, all state lives either in the resources on the server, or in the client, which is where
sessions come in.

### Sessions

HTTP is a stateless protocol, cookie-based sessions are the easiest way to keep state between requests. They are signed
with `app.secrets` to prevent tampering, and can optionally be encrypted with `app.session.encrypted = True` (which
requires the `mojolicious[encrypted]` extra).

## Prototype

A login form with a fake user model as a single file prototype.

```python
from mojolicious import App

app = App()

USERS = {'joel': 'las3rs', 'marcus': 'lulz', 'sebastian': 'secr3t'}


@app.any(['GET', 'POST'], '/')
async def index(ctx):
    v = await ctx.validation()
    if v.has_data:
        v.required('user', 'trim')
        v.required('pass')
        if not v.has_error() and USERS.get(v.param('user')) == v.param('pass'):
            session = ctx.session
            session['user'] = v.param('user')
            ctx.flash['message'] = 'Thanks for logging in.'
            return await ctx.redirect_to('protected')
    await ctx.render(inline=LOGIN)


async def logged_in(ctx):
    if 'user' in ctx.session:
        return True
    await ctx.redirect_to('index')
    return False


auth = app.under('/').to(logged_in)


@auth.get('/protected')
async def protected(ctx):
    await ctx.render(inline=PROTECTED, user=ctx.session['user'], message=ctx.flash.get('message'))


@app.get('/logout')
async def logout(ctx):
    ctx.session['expires'] = 1
    await ctx.redirect_to('index')


LOGIN = """
{% call tags.form_for('index') %}
  {{ tags.text_field('user') }} {{ tags.password_field('pass') }} {{ tags.submit_button('Login') }}
{% endcall %}
"""

PROTECTED = """
{% if message %}<b>{{ message }}</b>{% endif %}
Welcome {{ user }}. {{ tags.link_to('logout', 'Logout') }}
"""

app.start()
```

## Final Application

Generate a full application structure with the `mojolicious` command.

```
$ mkdir myapp && cd myapp
$ mojolicious create-full-app
  [write] app.py
  [write] config.toml
  [write] controllers/__init__.py
  [write] controllers/example.py
  [write] models/__init__.py
  [write] views/layouts/default.html.jinja
  [write] views/example/welcome.html.jinja
  [write] public/index.html
  [write] public/assets/.keep
  [write] tests/test_example.py
  [write] pyproject.toml
```

### Application

The application file only contains the setup, with configuration from `config.toml`.

```python
from mojolicious import App
from mojolicious.plugins import toml_config

from models.users import Users

app = App()
app.plugin(toml_config)
app.secrets = app.config['secrets']


@app.on_start
async def start(app):
    app.models.users = Users()


app.any(['GET', 'POST'], '/').to('login#index').name('index')
logged_in = app.under('/').to('login#logged_in')
logged_in.get('/protected').to('login#protected')
app.get('/logout').to('login#logout')

app.start()
```

### Model

Models are plain Python classes, they can be tested without the web framework.

```python
# models/users.py
class Users:
    def __init__(self):
        self._users = {'joel': 'las3rs', 'marcus': 'lulz', 'sebastian': 'secr3t'}

    def check(self, user, password):
        return self._users.get(user) == password
```

### Controller

Controllers are modules with action functions, they are found through `app.router.namespaces`.

```python
# controllers/login.py
async def index(ctx):
    v = await ctx.validation()
    if v.has_data:
        v.required('user', 'trim')
        v.required('pass')
        if not v.has_error() and ctx.models.users.check(v.param('user'), v.param('pass')):
            ctx.session['user'] = v.param('user')
            ctx.flash['message'] = 'Thanks for logging in.'
            return await ctx.redirect_to('protected')
    # Renders "views/login/index.html.jinja" automatically


async def logged_in(ctx):
    if 'user' in ctx.session:
        return True
    await ctx.redirect_to('index')
    return False


async def protected(ctx):
    await ctx.render(message=ctx.flash.get('message'))


async def logout(ctx):
    ctx.session['expires'] = 1
    await ctx.redirect_to('index')
```

### Views

Views are stored in `views/controller/action.html.jinja`.

```html+jinja
{# views/login/index.html.jinja #}
{% set layout = 'default' %}
{% call tags.form_for('index') %}
  {{ tags.text_field('user') }} {{ tags.password_field('pass') }} {{ tags.submit_button('Login') }}
{% endcall %}
```

### Tests

```python
# tests/test_login.py
import pytest

from app import app


@pytest.fixture
def t():
    with app.test_ua() as t:
        yield t


def test_login(t):
    t.get_ok('/').status_is(200).element_exists('form input[name="user"]')
    t.post_ok('/', form={'user': 'sebastian', 'pass': 'secr3t'}).status_is(302)
    t.header_like('Location', r'/protected$')
```

```
$ pytest
```

## More

You can continue with the [Cookbook](Cookbook.md) now.
