
# User-Agent

The Mojolicious HTTP and WebSocket user-agent, and the HTML/XML DOM.

## Tutorial

The user-agent is available as `app.ua` and `ctx.ua` in your application, but it can also be used independently.

```python
from mojolicious import UserAgent


async def main():
    async with UserAgent() as ua:
        res = await ua.get('https://mojolicious.org')
        title = (await res.html()).at('title').text()
        print(f'{res.status}: {title}')
```

### User-Agent Options

```python
ua = UserAgent(
    # Base URL to resolve relative URLs against
    base_url='https://mojolicious.org',
    # Follow up to 3 redirects
    max_redirects=3,
    # Value of the User-Agent header
    name='MyCrawler/1.0',
    # Use an HTTP proxy
    proxy='http://127.0.0.1:8080',
    # Do not verify TLS certificates
    insecure=True,
    # Custom certificate authority, and a client certificate
    ca='/etc/ssl/ca.crt',
    cert='/etc/ssl/client.crt',
    key='/etc/ssl/client.key',
    # Limit the size of response bodies (default 2 GiB)
    max_response_size=16 * 1024 * 1024,
    # Connect timeout in seconds
    connect_timeout=5,
    # Do not store or send cookies
    cookies=False,
    # Connect over a UNIX domain socket
    uds='/var/run/app.sock',
    # Inactivity timeout in seconds
    timeout=10,
)
```

### Request Options

All request methods take the same options.

```python
res = await ua.request(
    'POST',
    'https://example.com/search',
    # Additional headers
    headers={'Accept': 'application/json'},
    # Query parameters (lists for repeated parameters, None to leave one out)
    query={'page': 2, 'tag': ['web', 'mojo']},
    # Form parameters (urlencoded, or multipart with files)
    form={'q': 'mojo'},
    # File uploads
    files={'avatar': ('avatar.png', b'...', 'image/png'), 'report': Path('report.pdf')},
    # Basic authentication
    auth='user:password',
    # Read the body lazily, for large responses or Server-Sent Events
    stream=False,
    # Use the cookie jar, to send and store cookies
    with_jar=True,
)
res = await ua.put('https://example.com/api', json={'hello': 'world'})
res = await ua.post('https://example.com/api', yaml={'hello': 'world'})
res = await ua.post('https://example.com/raw', body=b'Raw data', headers={'Content-Type': 'text/plain'})
```

Shortcuts are available for all request methods, `get`, `post`, `put`, `patch`, `delete`, `head`, `options`, and
`query`.

### Response Headers

```python
res = await ua.get('https://mojolicious.org')
if res.is_success:
    print(res.status, res.status_message, res.type)
    print(res.get('Server'), res.headers.get_all('Set-Cookie'))
```

### Response Body

The body can be read in many different ways.

```python
text = await res.text()
data = await res.json()
data = await res.yaml()
dom = await res.html()
dom = await res.xml()
raw = await res.buffer()
await res.save('/tmp/mojo.html')
```

Responses larger than 1 MiB are kept in a temporary file, and only read into memory when you ask for the whole body,
so `res.save()` can store large downloads without using much memory. With the `stream` option the body is not read
at all, and you can process it as it arrives.

```python
async with UserAgent() as ua:
    res = await ua.get('https://example.com/large.bin', stream=True)
    async for chunk in res:
        handle(chunk)
```

### Cookies

Cookies are stored and sent automatically, for the whole lifetime of the user-agent.

They can also be disabled for a single request, including redirects. Cookies are then neither sent from the cookie jar,
nor stored in it.

```python
res = await ua.get('https://mojolicious.org', with_jar=False)
```

The `app.ua` and `ctx.ua` user-agent is shared by all requests, and so are its cookies. Use `with_jar=False` for requests
made for a specific user, otherwise their cookies would also be sent with requests made for other users. The proxy
helpers do that by default.

### WebSockets

WebSocket connections have the same API as on the server side, they can be used as async iterators.

```python
async with ua.websocket('wss://example.com/echo') as ws:
    await ws.send('Hello!')
    async for message in ws:
        print(message)
        await ws.close()
```

Use `json=True` to encode and decode all messages as JSON, and `protocols=[...]` to negotiate a subprotocol.

### Server-Sent Events

```python
res = await ua.get('https://example.com/events', stream=True)
async for event in res.sse():
    print(event.type, event.id, event.text)
```

### Hooks

`request` and `websocket` hooks can modify the options before every request.

```python
def add_token(ua, options):
    options.headers['Authorization'] = 'Bearer secret'


ua.add_hook('request', add_token)
```

### Command Line

The `mojolicious get` command uses the user-agent to perform requests from the command line, and can extract data
with CSS selectors or JSON Pointers, see the [Cookbook](Cookbook.md#command-line) for more examples.

```
$ mojolicious get mojolicious.org 'head > title' text
```

### Debugging

Set the `MOJO_CLIENT_DEBUG` environment variable to see everything the user-agent sends and receives on `STDERR`,
encrypted connections are shown after decryption.

```
$ MOJO_CLIENT_DEBUG=1 mojolicious get https://mojolicious.org
```

## DOM

The HTML/XML parser with CSS selector support is built right in. It is very relaxed and handles all kinds of broken
markup, and XML mode is detected automatically for documents starting with an XML declaration.

```python
from mojolicious.dom import DOM

dom = DOM('<div><p id="a">Test</p><p id="b">123</p></div>')

# Find
print(dom.at('#b').text())
print([p.text() for p in dom.find('p')])
print([p.attr['id'] for p in dom.find('[id]')])

# Iterate
for p in dom.find('p[id]'):
    print(p.attr['id'], p.text())

# Navigate
print(dom.at('#a').next().text())
print(dom.at('#b').parent().tag)

# Modify
dom.at('div p').append('<p id="c">456</p>')
dom.at('#c').prepend(DOM.new_tag('p', 'Hello', id='d'))
for p in dom.find(':not(p)'):
    p.strip()

# Render
print(str(dom))
```

### Selectors

All CSS selectors that make sense for a standalone parser are supported.

| Selector | Description |
|---|---|
| `*`, `E`, `.class`, `#id` | Any element, elements of type `E`, class and id |
| `[foo]`, `[foo="bar"]`, `[foo~="bar"]`, `[foo^="bar"]`, `[foo$="bar"]`, `[foo*="bar"]`, `[foo\|="en"]` | Attributes, with `i` and `s` flags |
| `:not(...)`, `:is(...)`, `:has(...)`, `:scope` | Logical pseudo-classes |
| `:root`, `:empty`, `:checked`, `:link`, `:any-link`, `:visited` | Element pseudo-classes |
| `:first-child`, `:last-child`, `:only-child`, `:first-of-type`, `:last-of-type`, `:only-of-type` | Structural pseudo-classes |
| `:nth-child(an+b)`, `:nth-last-child(an+b)`, `:nth-of-type(an+b)`, `:nth-last-of-type(an+b)` | Positional pseudo-classes |
| `:text(string)`, `:text(/regex/i)` | Elements containing text |
| `E F`, `E > F`, `E + F`, `E ~ F`, `E, F` | Combinators and selector lists |
| `ns\|E`, `*\|E`, `\|E` | Namespaces |

### Methods

| Method | Description |
|---|---|
| `at(selector)`, `find(selector)`, `matches(selector)` | Find elements |
| `ancestors()`, `children()`, `following()`, `preceding()` | Lists of related elements, with optional selector |
| `next()`, `previous()`, `parent()`, `root()` | Related elements |
| `attr`, `tag`, `text(recursive=)`, `content()`, `val()` | Element data |
| `namespace()`, `selector()` | Namespace URI and unique selector |
| `append()`, `prepend()`, `replace()`, `remove()`, `strip()`, `wrap()` | Modify the tree |
| `append_content()`, `prepend_content()`, `replace_content()`, `wrap_content()` | Modify element content |
| `type`, `child_nodes()`, `descendant_nodes()`, `following_nodes()`, `preceding_nodes()`, `next_node()`, `previous_node()` | Nodes of all types, including text and comments |
| `DOM.new_tag(name, content, **attrs)` | Generate a new element |

## Testing

Applications can be tested with the test user-agent, which is described in the [Testing](Testing.md) guide.

## More

You can continue with the [Testing](Testing.md) guide now.
