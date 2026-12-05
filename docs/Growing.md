
# Growing

Starting a single file prototype from scratch and growing it into a well-structured application.

## Concepts

Essentials every Mojolicious developer should know.

### Model View Controller

MVC is a software architectural pattern for graphical user interface programming originating in Smalltalk-80, that
separates application logic, presentation, and input.

```
         +------------+    +-------+    +------+
Input -> | Controller | -> | Model | -> | View | -> Output
         +------------+    +-------+    +------+
```

A slightly modified version of the pattern moving some application logic into the controller is the foundation of
pretty much every web framework these days, including Mojolicious.

```
            +----------------+     +-------+
Request  -> |                | <-> | Model |
            |                |     +-------+
            |   Controller   |
            |                |     +-------+
Response <- |                | <-> | View  |
            +----------------+     +-------+
```

The controller receives a request from a user, passes incoming data to the model and retrieves data from it, which
then gets turned into an actual response by the view. But note that this pattern is just a guideline that most of the
time results in cleaner more maintainable code, not a rule that should be followed at all costs. In Mojolicious,
controllers are modules with action functions, views are Jinja templates, and models are whatever you want them to be.

### REpresentational State Transfer

REST is a software architectural style for distributed hypermedia systems such as the web. While it can be applied to
many protocols it is most commonly used with HTTP these days. In REST terms, when you are opening a URL like
`https://mojolicious.org/foo` with your browser, you are basically asking the web server for the HTML representation
of the `https://mojolicious.org/foo` resource.

```
+--------+                                   +--------+
|        | -> https://mojolicious.org/foo -> |        |
| Client |                                   | Server |
|        | <-  <html>Mojo rocks!</html>   <- |        |
+--------+                                   +--------+
```

The fundamental idea here is that all resources are uniquely addressable with URLs and every resource can have
different representations such as HTML, RSS, or JSON. User interface concerns are separated from data storage concerns
and all session state is kept client-side.

```
+---------+                        +------------+
|         | ->    PUT /foo      -> |            |
|         | ->    Hello World!  -> |            |
|         |                        |            |
|         | <-    201 CREATED   <- |            |
|         |                        |            |
|         | ->    GET /foo      -> |            |
| Browser |                        | Web Server |
|         | <-    200 OK        <- |            |
|         | <-    Hello World!  <- |            |
|         |                        |            |
|         | ->    DELETE /foo   -> |            |
|         |                        |            |
|         | <-    200 OK        <- |            |
+---------+                        +------------+
```

While HTTP methods such as `PUT`, `GET`, and `DELETE` are not directly part of REST they go well with it and are
commonly used to manipulate resources.

### Sessions

HTTP was designed as a stateless protocol, web servers don't know anything about previous requests, which makes
user-friendly login systems tricky. Sessions solve this problem by allowing web applications to keep stateful
information across several HTTP requests.

```
GET /login?user=sebastian&pass=s3cret HTTP/1.1
Host: mojolicious.org

HTTP/1.1 200 OK
Set-Cookie: sessionid=987654321
Content-Length: 16

Hello sebastian.

GET /protected HTTP/1.1
Host: mojolicious.org
Cookie: sessionid=987654321

HTTP/1.1 200 OK
Set-Cookie: sessionid=987654321
Content-Length: 22

Hello again sebastian.
```

Traditionally all session data was stored on the server-side and only session IDs were exchanged between browser and
web server in the form of cookies.

```
Set-Cookie: mojolicious=base64(json(session))--hmac-sha256(base64(json(session)))
```

In Mojolicious however we are taking this concept one step further by storing everything JSON serialized and Base64
encoded in HMAC-SHA256 signed cookies, which is more compatible with the REST philosophy and reduces infrastructure
requirements. With `app.session.encrypted = True` the cookies are encrypted with AES-GCM instead, which requires the
`mojolicious[encrypted]` extra.

### Test-Driven Development

TDD is a software development process where the developer starts writing failing test cases that define the desired
functionality and then moves on to producing code that passes these tests. There are many advantages such as always
having good test coverage and code being designed for testability, which will in turn often prevent future changes from
breaking old code.

## Prototype

Single file prototypes are a great way to try out a new idea as quickly as possible, and Mojolicious makes them just as
powerful as well-structured applications.

### Differences

You likely know the feeling, you've got a really cool idea and want to try it as quickly as possible, that's exactly
why prototypes don't need more than a single file.

```
app.py   # Views can be inlined as strings
```

Well-structured applications on the other hand are much closer to a well organized Python project to maximize
maintainability.

```
myapp                            # Application directory
|- app.py                        # Application setup and routes
|- config.toml                   # Configuration file
|- pyproject.toml                # Project metadata and dependencies
|- controllers                   # Controller modules
|  +- example.py                 # Controller with actions
|- models                        # Model modules
|- tests                         # Tests
|  +- test_example.py            # Random test
|- public                        # Static files (served automatically)
|  |- assets                     # Static assets created by bundlers
|  +- index.html                 # Static HTML file
+- views                         # Views
   |- layouts                    # Views for layouts
   |  +- default.html.jinja      # Layout view
   +- example                    # Views for the "example" controller
      +- welcome.html.jinja      # View for the "welcome" action
```

Both application skeletons can be automatically generated with the `mojolicious` command.

```
$ mojolicious create-lite-app
$ mojolicious create-full-app
```

Feature-wise both are equal, the only real differences are organizational, so each one can be gradually transformed
into the other.

### Foundation

We start our new application with a single Python file.

```
$ mkdir myapp
$ cd myapp
$ touch app.py
```

This will be the foundation for our login manager example application.

```python
from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(text='Hello World!')


app.start()
```

The built-in web server makes working on your application a lot of fun thanks to automatic reloading.

```
$ python app.py server --reload
Web application available at http://127.0.0.1:3000/
```

Just save your changes and they will be automatically in effect the next time you refresh your browser.

### A Bird's-Eye View

It all starts with an HTTP request like this, sent by your browser.

```
GET / HTTP/1.1
Host: localhost:3000
```

Once the request has been received by the web server, it will be passed on to your application, where it will be
handled in a few simple steps.

1. Check if a static file exists that would meet the requirements.
2. Try to find a route that would meet the requirements.
3. Dispatch the request to this route, usually reaching one or more actions.
4. Process the request, maybe generating a response with the renderer.
5. Return control to the web server, which sends the response, or keeps streaming it for real-time features like
   WebSockets and Server-Sent Events.

With our application the router would have found an action in step 2, and rendered some text in step 4, resulting in an
HTTP response like this being sent back to the browser.

```
HTTP/1.1 200 OK
Content-Length: 12

Hello World!
```

### Model

In Mojolicious we consider web applications simple frontends for existing business logic. That means Mojolicious is by
design entirely model layer agnostic, and you just use whatever Python modules you like most.

```
$ mkdir models
$ touch models/users.py
```

Our login manager will use a plain old Python class abstracting away all logic related to matching usernames and
passwords. The name `models.users` is an arbitrary choice, and is simply used to make the separation of concerns more
visible.

```python
# models/users.py
import hmac

USERS = {'joel': 'las3rs', 'marcus': 'lulz', 'sebastian': 'secr3t'}


class Users:
    def check(self, user, password):
        # Compare passwords in constant time to prevent timing attacks
        expected = USERS.get(user)
        return expected is not None and hmac.compare_digest(expected.encode(), password.encode())
```

Models are stored in `app.models`, which makes them available to all actions as `ctx.models`. Models that need to
connect to databases or other services can also be initialized during startup with `app.on_start`.

```python
from mojolicious import App

from models.users import Users

app = App()
app.models.users = Users()


# /?user=sebastian&pass=secr3t
@app.any('/')
async def index(ctx):
    params = await ctx.params()
    user = params.get('user', '')
    if ctx.models.users.check(user, params.get('pass', '')):
        return await ctx.render(text=f'Welcome {user}.')
    await ctx.render(text='Wrong username or password.')


app.start()
```

The method `ctx.params()` is used to access query parameters and `POST` parameters, all at once.

### Testing

In Mojolicious we take testing very seriously and try to make it a pleasant experience. The test user-agent starts your
application with a real web server, and has many fun state-of-the-art features such as CSS selectors.

```
$ mkdir tests
$ touch tests/test_login.py
```

To make your application importable from tests, tell [pytest](https://pytest.org) about the application directory in
your `pyproject.toml`.

```toml
# pyproject.toml
[tool.pytest.ini_options]
pythonpath = ["."]
```

The tests describe how our login manager is supposed to work.

```python
# tests/test_login.py
import pytest

from app import app
from mojolicious import TestUserAgent


@pytest.fixture
def t():
    # Follow redirects
    with TestUserAgent(app, max_redirects=1) as t:
        yield t


def test_login(t):
    # HTML login form exists
    t.get_ok('/').status_is(200)
    t.element_exists('form input[name="user"]').element_exists('form input[name="pass"]')
    t.element_exists('form input[type="submit"]')

    # Login with valid credentials
    t.post_ok('/', form={'user': 'sebastian', 'pass': 'secr3t'}).status_is(200)
    t.text_like('html body', r'Welcome sebastian')

    # Accessing a protected page
    t.get_ok('/protected').status_is(200).text_like('a', r'Logout')

    # HTML login form shows up again after logout
    t.get_ok('/logout').status_is(200)
    t.element_exists('form input[name="user"]').element_exists('form input[name="pass"]')
    t.element_exists('form input[type="submit"]')
```

Your application won't pass these tests yet, but from now on you can use them to check your progress.

```
$ pytest
$ pytest -v tests/test_login.py
```

Or perform quick requests right from the command line with the `get` command.

```
$ python app.py get /
Wrong username or password.

$ python app.py get -v '/?user=sebastian&pass=secr3t'
HTTP/1.1 200 OK
date: Fri, 04 Dec 2026 17:05:00 GMT
server: uvicorn
content-type: text/plain; charset=utf-8
content-length: 18

Welcome sebastian.
```

### State Keeping

Sessions in Mojolicious pretty much just work out of the box once you start using `ctx.session`, there is no setup
required, but we suggest setting a more secure passphrase with `app.secrets`.

```python
app.secrets = ['Mojolicious rocks']
```

This passphrase is used by the HMAC-SHA256 algorithm to make signed cookies tamper resistant and can be changed at any
time to invalidate all existing sessions. To rotate passphrases without invalidating sessions, put the new one first,
the others are still used to verify existing cookies.

```python
ctx.session['user'] = 'sebastian'
user = ctx.session.get('user')
```

By default all sessions expire after one hour, for more control you can use the `expiration` session value to set an
expiration date in seconds from now.

```python
ctx.session['expiration'] = 3600
```

An expiration of `0` lets the session last until the browser is closed.

```python
ctx.session['expiration'] = 0
```

The `expires` session value can be used to set an absolute expiration date in epoch seconds instead, and the whole
session can be deleted by setting it to a date in the past.

```python
ctx.session['expires'] = 1
```

For data that should only be visible on the next request, like a confirmation message after a `302` redirect performed
with `ctx.redirect_to()`, you can use the flash.

```python
ctx.flash['message'] = 'Everything is fine.'
await ctx.redirect_to('goodbye')
```

Just remember that all session data gets serialized as JSON and stored in signed cookies, which usually have a `4096`
byte (4 KiB) limit, depending on browser.

### Final Prototype

A final `app.py` prototype passing all of the tests above could look like this.

```python
# app.py
from mojolicious import App

from models.users import Users

app = App()

# Make signed cookies tamper resistant
app.secrets = ['Mojolicious rocks']

app.models.users = Users()


# Main login action
@app.any(['GET', 'POST'], '/')
async def index(ctx):
    v = await ctx.validation()
    if v.has_data:
        v.required('user', 'trim')
        v.required('pass')
        if not v.has_error() and ctx.models.users.check(v.param('user'), v.param('pass')):
            # Store username in session and redirect with a 302 response
            ctx.session['user'] = v.param('user')
            ctx.flash['message'] = 'Thanks for logging in.'
            return await ctx.redirect_to('protected')

    # Render inline view with layout
    await ctx.render(inline=INDEX, inline_layout=LAYOUT)


# Make sure user is logged in for actions nested under this route
async def logged_in(ctx):
    if 'user' in ctx.session:
        return True
    await ctx.redirect_to('index')
    return False


auth = app.under('/').to(logged_in)


# A protected page that can only be reached when logged in
@auth.get('/protected')
async def protected(ctx):
    await ctx.render(inline=PROTECTED, inline_layout=LAYOUT, message=ctx.flash.get('message'))


# Logout action
@app.get('/logout')
async def logout(ctx):
    # Expire and in turn clear session automatically
    ctx.session['expires'] = 1

    # Redirect to main page with a 302 response
    await ctx.redirect_to('index')


INDEX = """
{% call tags.form_for('index') %}
  {% if ctx.req.method == 'POST' %}<b>Wrong name or password, please try again.</b><br>{% endif %}
  Name:<br>
  {{ tags.text_field('user') }}<br>
  Password:<br>
  {{ tags.password_field('pass') }}<br>
  {{ tags.submit_button('Login') }}
{% endcall %}
"""

PROTECTED = """
{% if message %}<b>{{ message }}</b><br>{% endif %}
Welcome {{ ctx.session.user }}.<br>
{{ tags.link_to('logout', 'Logout') }}
"""

LAYOUT = """
<!DOCTYPE html>
<html>
  <head><title>Login Manager</title></head>
  <body>{{ content.main }}</body>
</html>
"""

app.start()
```

And the directory structure should be looking like this now.

```
myapp
|- app.py
|- pyproject.toml
|- models
|  +- users.py
+- tests
   +- test_login.py
```

Our views are using quite a few features of the renderer, the [Rendering](Rendering.md) guide explains them all in
great detail.

## Well-Structured Application

Due to the flexibility of Mojolicious there are many variations of the actual growing process, but this should give you
a good overview of the possibilities.

### Views

Views are our view layer, and usually bound to controllers, so they get moved from strings into files in the
`views` directory, named after the controller and action they belong to.

```html+jinja
{# views/login/index.html.jinja #}
{% set layout = 'default' %}
{% call tags.form_for('index') %}
  {% if ctx.req.method == 'POST' %}<b>Wrong name or password, please try again.</b><br>{% endif %}
  Name:<br>
  {{ tags.text_field('user') }}<br>
  Password:<br>
  {{ tags.password_field('pass') }}<br>
  {{ tags.submit_button('Login') }}
{% endcall %}
```

```html+jinja
{# views/login/protected.html.jinja #}
{% set layout = 'default' %}
{% if message %}<b>{{ message }}</b><br>{% endif %}
Welcome {{ ctx.session.user }}.<br>
{{ tags.link_to('logout', 'Logout') }}
```

The layout is shared by both views.

```html+jinja
{# views/layouts/default.html.jinja #}
<!DOCTYPE html>
<html>
  <head><title>Login Manager</title></head>
  <body>{{ content.main }}</body>
</html>
```

### Controller

To maximize maintainability it makes sense to split our action code from its routing information. Controllers are
plain modules with action functions in the `controllers` directory, and the action code does not need to change at
all, except that views are now selected automatically.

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

    # Render "views/login/index.html.jinja"
    await ctx.render()


async def logged_in(ctx):
    if 'user' in ctx.session:
        return True
    await ctx.redirect_to('index')
    return False


async def protected(ctx):
    # Render "views/login/protected.html.jinja"
    await ctx.render(message=ctx.flash.get('message'))


async def logout(ctx):
    ctx.session['expires'] = 1
    await ctx.redirect_to('index')
```

### Application

The application file can now be reduced to model and routing information, and configuration values like secrets
move into a config file.

```toml
# config.toml
secrets = ["Mojolicious rocks"]
```

```python
# app.py
from mojolicious import App
from mojolicious.plugins import toml_config

from models.users import Users

app = App()
app.plugin(toml_config)
app.secrets = app.config['secrets']
app.models.users = Users()

app.any(['GET', 'POST'], '/').to('login#index').name('index')
logged_in = app.under('/').to('login#logged_in')
logged_in.get('/protected').to('login#protected').name('protected')
app.get('/logout').to('login#logout').name('logout')

app.start()
```

The router allows many different route variations, the [Routing](Routing.md) guide explains them all in great detail.

### Tests

The tests don't need to change at all, they still pass, and that is the real power of test-driven development.

```
$ pytest
```

And our final directory structure should be looking like this.

```
myapp
|- app.py
|- config.toml
|- pyproject.toml
|- controllers
|  +- login.py
|- models
|  +- users.py
|- tests
|  +- test_login.py
+- views
   |- layouts
   |  +- default.html.jinja
   +- login
      |- index.html.jinja
      +- protected.html.jinja
```

Test-driven development takes a little getting used to, but can be a very powerful tool.

## More

You can continue with the [Cookbook](Cookbook.md) now.
