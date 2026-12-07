"""Test user agent, the counterpart to Test::Mojo."""

import asyncio
import json
import re
import socket
import threading
from collections.abc import AsyncIterator, Coroutine
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Any, Unpack
from urllib.parse import urlsplit

import uvicorn
import yaml

from mojolicious.asgi import startup
from mojolicious.debug import server_debug
from mojolicious.sse import SSEEvent
from mojolicious.user_agent import RequestKwargs, UserAgent, WebSocketKwargs
from mojolicious.user_agent.response import UserAgentResponse
from mojolicious.util import json_pointer
from mojolicious.websocket import WebSocket, WebSocketClosed

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.dom import DOM


class TestServer:
    """Run an application with a real web server on a random port, in a background thread with its own event loop."""

    def __init__(self, app: 'App') -> None:
        self.app = app
        self.loop = asyncio.new_event_loop()
        self.port = 0
        self._server: uvicorn.Server | None = None
        self._serve_task: asyncio.Task[None] | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        """Base URL of the server."""
        return f'http://127.0.0.1:{self.port}'

    def run[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        """Run a coroutine in the event loop of the server and wait for the result."""
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result()

    def start(self) -> None:
        """Start the application and the server, errors from `app:start` and `server:start` hooks are raised as
        they are."""
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        self.port = sock.getsockname()[1]
        http = 'mojolicious.debug:DebugHTTPProtocol' if server_debug() else 'auto'
        # The application is started here instead of with the lifespan protocol, where uvicorn would only log hook
        # errors (like mojo.js)
        config = uvicorn.Config(self.app, http=http, log_level='warning', ws='websockets-sansio', lifespan='off')
        server = self._server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None  # pyright: ignore[reportAttributeAccessIssue]
        self._thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self._thread.start()

        try:
            self.run(startup(self.app))
        except BaseException:
            sock.close()
            self._close_loop()
            raise
        try:
            self._serve_task = self.run(_serve(server, sock))
        except BaseException:
            sock.close()
            self._stop_app()
            raise

    def stop(self) -> None:
        """Stop the server and the application, errors from `server:stop` and `app:stop` hooks are raised as they
        are."""
        if self._server is None or self._serve_task is None:
            return
        self._server.should_exit = True
        try:
            self.run(_wait_stopped(self._serve_task))
        finally:
            self._stop_app()

    def _close_loop(self) -> None:
        if self._thread is None:
            return
        # Threads used by "asyncio.to_thread()", like for uploads and static files
        self.run(self.loop.shutdown_default_executor())
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(10)
        self.loop.close()
        self._server = self._serve_task = self._thread = None

    def _stop_app(self) -> None:
        try:
            self.run(self.app.hooks.server_stop(self.app))
        finally:
            self._close_loop()


async def _serve(server: uvicorn.Server, sock: socket.socket) -> asyncio.Task[None]:
    task = asyncio.create_task(server.serve(sockets=[sock]))
    # uvicorn has no event for this
    while not server.started:
        if task.done():
            task.result()
            raise RuntimeError('Test server did not start')
        await asyncio.sleep(0.01)
    return task


async def _wait_stopped(task: asyncio.Task[None]) -> None:
    await task


class TestUserAgent:
    """Test an application with chainable assertions, requests are made to a real web server running the
    application on a random port.

    >>> t = TestUserAgent(app)
    >>> t.get_ok('/').status_is(200).text_like('h1', r'Hello')
    >>> t.websocket_ok('/echo').send_ok('hi').message_ok().message_is('echo: hi').close_ok()
    >>> t.close()
    """

    __test__ = False

    def __init__(self, app: 'App', *, max_redirects: int = 0) -> None:
        # Restored by "close()", so the application is not changed for code that runs after the tests
        self._exception_format = app.exception_format
        app.exception_format = 'txt'
        self.app = app
        self.body = b''
        self.message: Any = None
        self.sse: SSEEvent | None = None
        self._dom: DOM | None = None
        self._res: UserAgentResponse | None = None
        self._server = TestServer(app)
        try:
            self._server.start()
        except BaseException:
            app.exception_format = self._exception_format
            raise
        self._ua = self._server.run(_new_ua(self._server.url, max_redirects))
        self._ws: WebSocket | None = None
        self._ws_task: _WebSocketTask | None = None
        self._sse_events: AsyncIterator[SSEEvent] | None = None

    def __enter__(self) -> 'TestUserAgent':
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    @property
    def dom(self) -> 'DOM':
        """HTML/XML DOM of the last response body.

        >>> token = t.dom.at('input[name=csrf_token]').attr['value']
        """
        return self._html()

    @property
    def res(self) -> UserAgentResponse:
        """Response of the last request."""
        if self._res is None:
            raise AssertionError('No response yet')
        return self._res

    @property
    def ua(self) -> UserAgent:
        """Underlying async user agent, it runs in the event loop of the test server."""
        return self._ua

    @property
    def url(self) -> str:
        """Base URL of the test server."""
        return self._server.url

    def run[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        """Run async code in the event loop of the test server, like requests with `app.ua` or model calls.

        >>> res = t.run(app.ua.get(t.url + '/'))
        """
        return self._server.run(coroutine)

    def close(self) -> None:
        """Close all connections and stop the test server."""
        if self._ws_task is not None:
            self._run(self._ws_task.stop())
            self._ws_task = None
        try:
            self._run(self._ua.aclose())
            self._server.stop()
        finally:
            self.app.exception_format = self._exception_format

    # Requests

    def delete_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `DELETE` request and check that it was successful."""
        return self._request_ok('DELETE', url, options)

    def get_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `GET` request and check that it was successful."""
        return self._request_ok('GET', url, options)

    def head_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `HEAD` request and check that it was successful."""
        return self._request_ok('HEAD', url, options)

    def options_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform an `OPTIONS` request and check that it was successful."""
        return self._request_ok('OPTIONS', url, options)

    def patch_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `PATCH` request and check that it was successful."""
        return self._request_ok('PATCH', url, options)

    def post_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `POST` request and check that it was successful."""
        return self._request_ok('POST', url, options)

    def put_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `PUT` request and check that it was successful."""
        return self._request_ok('PUT', url, options)

    def query_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `QUERY` request and check that it was successful."""
        return self._request_ok('QUERY', url, options)

    # Status and headers

    def header_exists(self, name: str) -> 'TestUserAgent':
        """Check that a response header exists."""
        assert name in self.res.headers, f'header "{name}" exists'
        return self

    def header_exists_not(self, name: str) -> 'TestUserAgent':
        """Check that a response header does not exist."""
        assert name not in self.res.headers, f'no "{name}" header'
        return self

    def header_is(self, name: str, value: str) -> 'TestUserAgent':
        """Check a response header for exact match."""
        assert self.res.get(name) == value, f'{name}: {value}'
        return self

    def header_isnt(self, name: str, value: str) -> 'TestUserAgent':
        """Opposite of `header_is`."""
        assert self.res.get(name) != value, f'not {name}: {value}'
        return self

    def header_like(self, name: str, pattern: str) -> 'TestUserAgent':
        """Check a response header for a regular expression match."""
        assert re.search(pattern, self.res.get(name) or '') is not None, f'{name} is similar'
        return self

    def status_is(self, status: int) -> 'TestUserAgent':
        """Check the response status code."""
        assert self.res.status == status, f'{status} {self.res.status_message}'
        return self

    def type_is(self, value: str) -> 'TestUserAgent':
        """Check the `Content-Type` header for exact match."""
        return self.header_is('Content-Type', value)

    def type_like(self, pattern: str) -> 'TestUserAgent':
        """Check the `Content-Type` header for a regular expression match."""
        return self.header_like('Content-Type', pattern)

    def header_unlike(self, name: str, pattern: str) -> 'TestUserAgent':
        """Opposite of `header_like`."""
        assert re.search(pattern, self.res.get(name) or '') is None, f'{name} is not similar'
        return self

    def status_isnt(self, status: int) -> 'TestUserAgent':
        """Opposite of `status_is`."""
        assert self.res.status != status, f'not {status}'
        return self

    def type_isnt(self, value: str) -> 'TestUserAgent':
        """Opposite of `type_is`."""
        return self.header_isnt('Content-Type', value)

    def type_unlike(self, pattern: str) -> 'TestUserAgent':
        """Opposite of `type_like`."""
        return self.header_unlike('Content-Type', pattern)

    # Body

    def body_is(self, value: str | bytes) -> 'TestUserAgent':
        """Check the response body for exact match."""
        assert self._body_value(value) == value, 'exact match for body'
        return self

    def body_isnt(self, value: str | bytes) -> 'TestUserAgent':
        """Opposite of `body_is`."""
        assert self._body_value(value) != value, 'no match for body'
        return self

    def body_like(self, pattern: str) -> 'TestUserAgent':
        """Check the response body for a regular expression match."""
        assert re.search(pattern, self.body.decode(errors='replace')) is not None, 'body is similar'
        return self

    def body_unlike(self, pattern: str) -> 'TestUserAgent':
        """Opposite of `body_like`."""
        assert re.search(pattern, self.body.decode(errors='replace')) is None, 'body is not similar'
        return self

    def json_has(self, pointer: str) -> 'TestUserAgent':
        """Check if the JSON response contains a value that can be identified with a JSON Pointer."""
        assert json_pointer(json.loads(self.body), pointer)[0], f'has value for JSON Pointer "{pointer}"'
        return self

    def json_is(self, value: Any, pointer: str = '') -> 'TestUserAgent':
        """Check the value extracted from the JSON response with a JSON Pointer, which defaults to the root."""
        assert json_pointer(json.loads(self.body), pointer)[1] == value, f'exact match for JSON Pointer "{pointer}"'
        return self

    def yaml_has(self, pointer: str) -> 'TestUserAgent':
        """Check if the YAML response contains a value that can be identified with a JSON Pointer."""
        assert json_pointer(yaml.safe_load(self.body), pointer)[0], f'has value for JSON Pointer "{pointer}"'
        return self

    def yaml_is(self, value: Any, pointer: str = '') -> 'TestUserAgent':
        """Check the value extracted from the YAML response with a JSON Pointer, which defaults to the root."""
        assert json_pointer(yaml.safe_load(self.body), pointer)[1] == value, f'exact match for JSON Pointer "{pointer}"'
        return self

    def json_hasnt(self, pointer: str) -> 'TestUserAgent':
        """Opposite of `json_has`."""
        assert not json_pointer(json.loads(self.body), pointer)[0], f'has no value for JSON Pointer "{pointer}"'
        return self

    def json_like(self, pattern: str, pointer: str = '') -> 'TestUserAgent':
        """Check the value extracted from the JSON response with a JSON Pointer for a regular expression match."""
        value = json_pointer(json.loads(self.body), pointer)[1]
        assert re.search(pattern, str(value)) is not None, f'similar match for JSON Pointer "{pointer}"'
        return self

    def json_unlike(self, pattern: str, pointer: str = '') -> 'TestUserAgent':
        """Opposite of `json_like`."""
        value = json_pointer(json.loads(self.body), pointer)[1]
        assert re.search(pattern, str(value)) is None, f'no similar match for JSON Pointer "{pointer}"'
        return self

    # HTML

    def attr_is(self, selector: str, name: str, value: str | None) -> 'TestUserAgent':
        """Check an attribute of the first element matching the CSS selector for exact match."""
        assert self._attr(selector, name) == value, f'exact match for {selector}'
        return self

    def element_exists(self, selector: str) -> 'TestUserAgent':
        """Check that an element matching the CSS selector exists."""
        assert self._html().at(selector) is not None, f'element for selector "{selector}" exists'
        return self

    def element_exists_not(self, selector: str) -> 'TestUserAgent':
        """Check that no element matching the CSS selector exists."""
        assert self._html().at(selector) is None, f'no element for selector "{selector}"'
        return self

    def text_is(self, selector: str, value: str) -> 'TestUserAgent':
        """Check the text content of the first element matching the CSS selector for exact match."""
        assert self._text(selector) == value, f'exact match for selector "{selector}"'
        return self

    def text_like(self, selector: str, pattern: str) -> 'TestUserAgent':
        """Check the text content of the first element matching the CSS selector for a regular expression match."""
        assert re.search(pattern, self._text(selector)) is not None, f'similar match for selector "{selector}"'
        return self

    def text_unlike(self, selector: str, pattern: str) -> 'TestUserAgent':
        """Opposite of `text_like`."""
        assert re.search(pattern, self._text(selector)) is None, f'no similar match for selector "{selector}"'
        return self

    def attr_isnt(self, selector: str, name: str, value: str | None) -> 'TestUserAgent':
        """Opposite of `attr_is`."""
        assert self._attr(selector, name) != value, f'no match for {selector}'
        return self

    def attr_like(self, selector: str, name: str, pattern: str) -> 'TestUserAgent':
        """Check an attribute of the first element matching the CSS selector for a regular expression match."""
        assert re.search(pattern, self._attr(selector, name) or '') is not None, f'similar match for {selector}'
        return self

    def attr_unlike(self, selector: str, name: str, pattern: str) -> 'TestUserAgent':
        """Opposite of `attr_like`."""
        assert re.search(pattern, self._attr(selector, name) or '') is None, f'no similar match for {selector}'
        return self

    def element_count_is(self, selector: str, count: int) -> 'TestUserAgent':
        """Check the number of elements matching the CSS selector."""
        assert len(self._html().find(selector)) == count, f'element count for selector "{selector}"'
        return self

    def text_isnt(self, selector: str, value: str) -> 'TestUserAgent':
        """Opposite of `text_is`."""
        assert self._text(selector) != value, f'no match for selector "{selector}"'
        return self

    # WebSocket

    def close_ok(self, code: int = 1000, reason: str = '') -> 'TestUserAgent':
        """Close the WebSocket connection."""
        self._run(self._websocket().close(code, reason))
        return self

    def closed_ok(self, code: int) -> 'TestUserAgent':
        """Wait for the WebSocket connection to be closed by the server and check the status code."""
        ws = self._websocket()
        try:
            while True:
                self._run(ws.receive())
        except WebSocketClosed as error:
            assert error.code == code, f'WebSocket closed with status {code}'
        return self

    def message_is(self, value: Any) -> 'TestUserAgent':
        """Check the last WebSocket message for exact match."""
        assert self.message == value, 'exact match for message'
        return self

    def message_like(self, pattern: str) -> 'TestUserAgent':
        """Check the last WebSocket message for a regular expression match."""
        assert isinstance(self.message, str) and re.search(pattern, self.message), 'message is similar'
        return self

    def message_ok(self) -> 'TestUserAgent':
        """Wait for the next WebSocket message to arrive."""
        try:
            self.message = self._run(self._websocket().receive())
        except WebSocketClosed as error:
            raise AssertionError('message received') from error
        return self

    def send_ok(self, message: Any) -> 'TestUserAgent':
        """Send a WebSocket message."""
        self._run(self._websocket().send(message))
        return self

    def websocket_ok(self, url: str, **options: Unpack[WebSocketKwargs]) -> 'TestUserAgent':
        """Open a WebSocket connection and check that the handshake was successful."""
        if self._ws_task is not None:
            self._run(self._ws_task.stop())
        self._ws_task = _WebSocketTask(self._ua.websocket(self._ws_url(url), **options))
        self._ws = self._run(self._ws_task.start())
        return self

    def json_message_has(self, pointer: str) -> 'TestUserAgent':
        """Check if the last WebSocket message is JSON and contains a value that can be identified with a JSON
        Pointer."""
        assert json_pointer(self._json_message(), pointer)[0], f'has value for JSON Pointer "{pointer}"'
        return self

    def json_message_hasnt(self, pointer: str) -> 'TestUserAgent':
        """Opposite of `json_message_has`."""
        assert not json_pointer(self._json_message(), pointer)[0], f'has no value for JSON Pointer "{pointer}"'
        return self

    def json_message_is(self, value: Any, pointer: str = '') -> 'TestUserAgent':
        """Check the value extracted from the last JSON WebSocket message with a JSON Pointer."""
        assert json_pointer(self._json_message(), pointer)[1] == value, f'exact match for JSON Pointer "{pointer}"'
        return self

    def json_message_like(self, pattern: str, pointer: str = '') -> 'TestUserAgent':
        """Check the value extracted from the last JSON WebSocket message for a regular expression match."""
        value = json_pointer(self._json_message(), pointer)[1]
        assert re.search(pattern, str(value)) is not None, f'similar match for JSON Pointer "{pointer}"'
        return self

    def json_message_unlike(self, pattern: str, pointer: str = '') -> 'TestUserAgent':
        """Opposite of `json_message_like`."""
        value = json_pointer(self._json_message(), pointer)[1]
        assert re.search(pattern, str(value)) is None, f'no similar match for JSON Pointer "{pointer}"'
        return self

    def message_isnt(self, value: Any) -> 'TestUserAgent':
        """Opposite of `message_is`."""
        assert self.message != value, 'no match for message'
        return self

    def message_unlike(self, pattern: str) -> 'TestUserAgent':
        """Opposite of `message_like`."""
        assert not (isinstance(self.message, str) and re.search(pattern, self.message)), 'message is not similar'
        return self

    # Server-Sent Events

    def get_sse_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `GET` request for Server-Sent Events and check that it was successful."""
        return self._request_ok('GET', url, {**options, 'stream': True})

    def post_sse_ok(self, url: str, **options: Unpack[RequestKwargs]) -> 'TestUserAgent':
        """Perform a `POST` request for Server-Sent Events and check that it was successful."""
        return self._request_ok('POST', url, {**options, 'stream': True})

    def sse_finish_ok(self) -> 'TestUserAgent':
        """Close the Server-Sent Events connection."""
        self._run(self.res.close())
        return self

    def sse_finished_ok(self) -> 'TestUserAgent':
        """Wait for the server to finish the Server-Sent Events stream."""
        events = self._sse_iterator()
        assert self._run(_next(events)) is None, 'event stream finished'
        return self

    def sse_id_is(self, value: str | None) -> 'TestUserAgent':
        """Check the id of the last event for exact match."""
        assert self.sse is not None and self.sse.id == value, 'exact match for event id'
        return self

    def sse_id_isnt(self, value: str | None) -> 'TestUserAgent':
        """Opposite of `sse_id_is`."""
        assert self.sse is not None and self.sse.id != value, 'no match for event id'
        return self

    def sse_ok(self) -> 'TestUserAgent':
        """Wait for the next Server-Sent Event to arrive."""
        self.sse = self._run(_next(self._sse_iterator()))
        assert self.sse is not None, 'event received'
        return self

    def sse_text_is(self, value: str) -> 'TestUserAgent':
        """Check the text of the last event for exact match."""
        assert self.sse is not None and self.sse.text == value, 'exact match for event text'
        return self

    def sse_text_isnt(self, value: str) -> 'TestUserAgent':
        """Opposite of `sse_text_is`."""
        assert self.sse is not None and self.sse.text != value, 'no match for event text'
        return self

    def sse_text_like(self, pattern: str) -> 'TestUserAgent':
        """Check the text of the last event for a regular expression match."""
        assert self.sse is not None and re.search(pattern, self.sse.text) is not None, 'event text is similar'
        return self

    def sse_text_unlike(self, pattern: str) -> 'TestUserAgent':
        """Opposite of `sse_text_like`."""
        assert self.sse is not None and re.search(pattern, self.sse.text) is None, 'event text is not similar'
        return self

    def sse_type_is(self, value: str) -> 'TestUserAgent':
        """Check the type of the last event for exact match."""
        assert self.sse is not None and self.sse.type == value, 'exact match for event type'
        return self

    def sse_type_isnt(self, value: str) -> 'TestUserAgent':
        """Opposite of `sse_type_is`."""
        assert self.sse is not None and self.sse.type != value, 'no match for event type'
        return self

    def reset_session(self) -> 'TestUserAgent':
        """Forget all cookies, to start a new session."""
        self._ua.clear_cookies()
        return self

    def _attr(self, selector: str, name: str) -> str | None:
        element = self._html().at(selector)
        return element.attr.get(name) if element is not None else None

    def _json_message(self) -> Any:
        message = self.message
        return json.loads(message) if isinstance(message, str | bytes) else message

    def _body_value(self, value: str | bytes) -> str | bytes:
        return self.body if isinstance(value, bytes) else self.body.decode(errors='replace')

    def _html(self) -> 'DOM':
        if self._dom is None:
            from mojolicious.dom import DOM

            self._dom = DOM(self.body.decode(errors='replace'))
        return self._dom

    def _text(self, selector: str) -> str:
        element = self._html().at(selector)
        return element.text() if element is not None else ''

    def _request_ok(self, method: str, url: str, options: RequestKwargs) -> 'TestUserAgent':
        self._res = self._run(self._ua.request(method, url, **options))
        self._dom = None
        self._sse_events = None
        self.body = b'' if options.get('stream') else self._run(self._res.buffer())
        return self

    def _run[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        return self._server.run(coroutine)

    def _sse_iterator(self) -> AsyncIterator[SSEEvent]:
        if self._sse_events is None:
            self._sse_events = self.res.sse()
        return self._sse_events

    def _websocket(self) -> WebSocket:
        if self._ws is None:
            raise AssertionError('No WebSocket connection yet')
        return self._ws

    def _ws_url(self, url: str) -> str:
        return url if urlsplit(url).scheme else self.url.replace('http', 'ws', 1) + url


class _WebSocketTask:
    """Keep a WebSocket connection open in a dedicated task, so it is opened and closed by the same task."""

    def __init__(self, context: AbstractAsyncContextManager[WebSocket]) -> None:
        self._context = context
        self._done = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> WebSocket:
        ready: asyncio.Future[WebSocket] = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._hold(ready))
        return await ready

    async def stop(self) -> None:
        self._done.set()
        if self._task is not None:
            await self._task

    async def _hold(self, ready: asyncio.Future[WebSocket]) -> None:
        try:
            async with self._context as ws:
                ready.set_result(ws)
                await self._done.wait()
        except Exception as error:
            if not ready.done():
                ready.set_exception(error)


async def _new_ua(base_url: str, max_redirects: int) -> UserAgent:
    return UserAgent(base_url=base_url, max_redirects=max_redirects)


async def _next(events: AsyncIterator[SSEEvent]) -> SSEEvent | None:
    return await anext(events, None)
