
# Testing

An introduction to testing Mojolicious applications with [pytest](https://pytest.org).

## Concepts

### Real Web Server

The test user-agent starts your application with a real web
server on a random port, so tests exercise exactly the same code paths as production traffic, including WebSockets
and Server-Sent Events.

### Chained Assertions

All methods of the test user-agent return the test user-agent itself, so requests and assertions can be chained. Every
assertion is a plain `assert` statement, and the pytest plugin of Mojolicious makes sure failures come with detailed
messages.

```python
def test_index(t):
    t.get_ok('/').status_is(200).type_like(r'html').text_is('h1', 'Welcome!')
```

## Basics

### Fixtures

The most common setup is a fixture that creates a test user-agent for your application, and stops its server again
when the tests are done.

```python
import pytest

from app import app


@pytest.fixture
def t():
    with app.test_ua() as t:
        yield t
```

Use `scope='module'` to share one server between all tests of a module, which is a lot faster. Just remember that
the test user-agent keeps cookies, so sessions then carry over from one test to the next, unless you call
`reset_session()`.

### Requests

There is a method for every HTTP request method, and they all accept the same options as the user-agent.

```python
def test_requests(t):
    t.get_ok('/', headers={'Accept': 'application/json'})
    t.post_ok('/login', form={'user': 'sri', 'pass': 'secr3t'})
    t.put_ok('/api/users/1', json={'name': 'Sara'})
    t.post_ok('/upload', files={'avatar': ('avatar.png', b'...', 'image/png')})
    t.delete_ok('/api/users/1')
```

Requests are expected to succeed, so failed connections fail the test, but any status code is fine until you check it.

### Status and Headers

```python
def test_headers(t):
    t.get_ok('/').status_is(200).status_isnt(500)
    t.header_is('Server', 'uvicorn').header_like('Content-Type', r'html').header_exists('Date')
    t.type_is('text/html; charset=utf-8').type_unlike(r'json')
```

### Content

The response body can be tested as text, JSON, YAML, or HTML. JSON and YAML values are selected with
[JSON Pointers](https://www.rfc-editor.org/rfc/rfc6901), and HTML elements with CSS selectors.

```python
def test_content(t):
    t.get_ok('/hello.txt').body_is('Hello World!').body_like(r'World')
    t.get_ok('/api/user').json_is({'name': 'Sara', 'roles': ['admin']})
    t.json_is('Sara', '/name').json_has('/roles/0').json_hasnt('/password').json_like(r'^S', '/name')
    t.get_ok('/').element_exists('nav a.active').element_count_is('ul li', 3)
    t.text_is('h1', 'Welcome!').text_like('p.lead', r'framework').attr_is('img', 'alt', 'Logo')
```

The last response is available as `t.res`, and its body as `t.body`.

### Sessions

The test user-agent keeps cookies just like a browser, so sessions work across requests. Use `reset_session()` to
start over.

```python
def test_login(t):
    t.post_ok('/login', form={'user': 'sri', 'pass': 'secr3t'}).status_is(302)
    t.get_ok('/protected').status_is(200)
    t.reset_session().get_ok('/protected').status_is(302)
```

### Redirects

Redirects are not followed by default, so they can be tested like any other response. To follow them, create the test
user-agent yourself with `max_redirects`.

```python
from mojolicious import TestUserAgent


def test_redirects():
    with app.test_ua() as t:
        t.get_ok('/old').status_is(302).header_like('Location', r'/new$')
    with TestUserAgent(app, max_redirects=3) as t:
        t.get_ok('/old').status_is(200).text_is('h1', 'New')
```

### Cookies

Cookies sent by your application can be tested like any other header.

```python
def test_cookies(t):
    t.get_ok('/theme/dark').header_like('Set-Cookie', r'^theme=dark;')
```

### Form Validation and CSRF Protection

Forms with a CSRF token can be tested by extracting the token from the form first.

```python
def test_form(t):
    t.get_ok('/form').status_is(200)
    token = t.dom.at('input[name=csrf_token]').attr['value']
    t.post_ok('/save', form={'name': 'sri', 'csrf_token': token}).status_is(200)
```

## Real-Time Web

### WebSockets

```python
def test_echo(t):
    t.websocket_ok('/echo').send_ok('Hello').message_ok().message_is('echo: Hello')
    t.send_ok('again').message_ok().message_like(r'again').close_ok()


def test_json(t):
    t.websocket_ok('/api', json=True).send_ok({'cmd': 'ping'}).message_ok().message_is({'pong': True})
    t.close_ok()


def test_server_close(t):
    t.websocket_ok('/bye').message_ok().closed_ok(4000)
```

Messages that contain JSON text can also be tested with `json_message_is()`, `json_message_has()`, and
`json_message_like()`.

### Server-Sent Events

```python
def test_events(t):
    t.get_sse_ok('/events').status_is(200).type_is('text/event-stream')
    t.sse_ok().sse_text_is('Event 0').sse_type_is('message')
    t.sse_ok().sse_text_is('Event 1')
    t.sse_finish_ok()
```

## Advanced

### Async Code

Your application runs in the event loop of the test server, async code that needs to share that loop, like requests
with `app.ua` or calls to models, can be run with `t.run()`.

```python
def test_models(t):
    user = t.run(app.models.users.find('sri'))
    assert user.name == 'sri'
```

### Mock Contexts

Helpers and URL generation can be tested without any server at all, with a mock context.

```python
def test_helpers():
    ctx = app.new_mock_context(path='/?name=sri')
    assert ctx.url_for('show_user', id=23) == '/user/23'
    assert ctx.greeting('Sara') == 'Hello Sara!'
```

### Debugging

To see everything the test server and the test user-agent send and receive, set the `MOJO_SERVER_DEBUG` or
`MOJO_CLIENT_DEBUG` environment variables. The output is part of the captured `STDERR` of failing tests, or shown
right away with `pytest -s`.

```
$ MOJO_CLIENT_DEBUG=1 pytest -s tests/test_login.py
```

### Exceptions

During tests the exception format of the application is plain text, so failed requests show the full traceback in
the response body, which is very helpful for debugging. The application log can be inspected with the `caplog`
fixture of pytest.

```python
def test_errors(t, caplog):
    t.get_ok('/boom').status_is(500).body_like(r'ValueError')
    assert 'Server error' in caplog.text
```

### Configuration

Tests often need a different configuration, like a separate database. Since the application gets imported by your
tests, set the `MOJO_CONFIG` environment variable in a `conftest.py` file, which pytest loads before your tests.

```python
# tests/conftest.py
import os
from pathlib import Path

os.environ['MOJO_CONFIG'] = str(Path(__file__).parent / 'test.toml')
```

### Extending the Test User-Agent

Custom assertions are just methods in a subclass of the test user-agent, they should return the test user-agent, so
they can be chained. Assertions in a `conftest.py` file also get detailed failure messages from pytest.

```python
from urllib.parse import urlsplit

from mojolicious import TestUserAgent


class MyTestUserAgent(TestUserAgent):
    def redirects_to(self, path):
        assert self.res.is_redirect, 'redirect'
        assert urlsplit(self.res.get('Location') or '').path == path, f'redirect to {path}'
        return self


def test_login():
    with MyTestUserAgent(app) as t:
        t.post_ok('/login', form={'user': 'sri', 'pass': 'secr3t'}).redirects_to('/protected')
```

## More

You can continue with the [Growing](Growing.md) guide now.
