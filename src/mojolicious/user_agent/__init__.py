"""HTTP and WebSocket user agent, the only package that uses `httpx2`."""

import asyncio
import base64
import http.cookiejar
import json as _json
import re
import ssl
import urllib.request
from collections.abc import AsyncGenerator, AsyncIterable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Literal, TypedDict, Unpack, overload, override

import httpx2
import wsproto.events
from httpx2.websockets import (
    AsyncWebSocketSession,
    WebSocketDisconnect,
    WebSocketNetworkError,
    WebSocketUpgradeError,
)

from mojolicious.debug import client_debug, debug_client
from mojolicious.hooks import USER_AGENT_HOOKS, Hooks, UserAgentHook
from mojolicious.params import Params
from mojolicious.renderer import UNSET
from mojolicious.user_agent.response import UserAgentError, UserAgentResponse
from mojolicious.util import yaml_dump
from mojolicious.websocket import WebSocket

type FileUpload = Path | tuple[str, bytes] | tuple[str, bytes, str]
type Query = Mapping[str, Any] | Params

# Request extension that tells our httpx2 event hooks if the cookie jar should be used
_WITH_JAR = 'mojo.with_jar'


@dataclass
class RequestOptions:
    """Options for a single request, can be modified by `request` hooks.

    >>> async def add_token(ua, options):
    ...     options.headers['Authorization'] = 'Bearer s3cret'
    >>> ua.add_hook('request', add_token)
    """

    method: str
    """Request method."""

    url: str
    """URL, relative ones are resolved with the base URL of the user agent."""

    headers: dict[str, str] = field(default_factory=dict[str, str])
    """Request headers."""

    query: Query | None = None
    """Query parameters."""

    body: bytes | AsyncIterable[bytes] | None = None
    """Request body, iterables are streamed."""

    json: Any = UNSET
    """Data to send as JSON."""

    yaml: Any = UNSET
    """Data to send as YAML."""

    form: Query | None = None
    """Form parameters."""

    files: Mapping[str, FileUpload] | None = None
    """Files to upload, together with the form parameters."""

    auth: str | None = None
    """Basic authentication credentials, with username and password separated by a colon."""

    stream: bool = False
    """Read the response body lazily."""

    with_jar: bool = True
    """Use the cookie jar."""


class RequestKwargs(TypedDict, total=False):
    """Keyword arguments for `UserAgent.request()` and the request methods."""

    headers: Mapping[str, str] | None
    query: Query | None
    body: str | bytes | AsyncIterable[bytes] | None
    json: Any
    yaml: Any
    form: Query | None
    files: Mapping[str, FileUpload] | None
    auth: str | None
    stream: bool
    with_jar: bool


class WebSocketKwargs(TypedDict, total=False):
    """Keyword arguments for `UserAgent.websocket()`."""

    headers: Mapping[str, str] | None
    query: Query | None
    json: bool
    protocols: list[str] | None
    auth: str | None
    with_jar: bool


@dataclass
class WebSocketOptions:
    """Options for a WebSocket connection, can be modified by `websocket` hooks.

    >>> async def add_protocol(ua, options):
    ...     options.protocols.append('v1.chat')
    >>> ua.add_hook('websocket', add_protocol)
    """

    url: str
    """URL, relative ones are resolved with the base URL of the user agent."""

    headers: dict[str, str] = field(default_factory=dict[str, str])
    """Handshake headers."""

    query: Query | None = None
    """Query parameters."""

    json: bool = False
    """Encode and decode messages as JSON automatically."""

    protocols: list[str] = field(default_factory=list[str])
    """Subprotocols to offer."""

    auth: str | None = None
    """Basic authentication credentials, with username and password separated by a colon."""

    with_jar: bool = True
    """Use the cookie jar."""


class UserAgent:
    """Async HTTP and WebSocket user agent with cookie support.

    >>> async with UserAgent() as ua:
    ...     res = await ua.get('https://mojolicious.org')
    ...     print((await res.html()).at('title').text())

    Connections are configured with keyword arguments.

    >>> ua = UserAgent(base_url='https://example.com', connect_timeout=3, timeout=20)
    >>> ua = UserAgent(ca='/etc/tls/ca.crt', cert='/etc/tls/client.crt', key='/etc/tls/client.key')
    >>> ua = UserAgent(proxy='http://127.0.0.1:8080')
    >>> ua = UserAgent(uds='/tmp/myapp.sock', base_url='http://localhost')
    """

    def __init__(
        self,
        *,
        base_url: str = '',
        ca: str | None = None,
        cert: str | None = None,
        connect_timeout: float | None = 10.0,
        cookies: bool = True,
        insecure: bool = False,
        key: str | None = None,
        max_redirects: int = 0,
        max_response_size: int | None = 2 * 1024 * 1024 * 1024,
        name: str = 'Mojolicious (Python)',
        proxy: str | None = None,
        timeout: float | None = 60.0,
        uds: str | None = None,
    ) -> None:
        self.base_url = base_url
        """Base URL relative URLs are resolved with."""

        self.hooks = Hooks(USER_AGENT_HOOKS)
        """Registered hooks, see `add_hook()` for how to add one."""

        self.max_redirects = max_redirects
        """Maximum number of redirects to follow, disabled by default.

        >>> ua.max_redirects = 3
        """

        self.max_response_size = max_response_size
        """Maximum size of response bodies in bytes, defaults to 2GiB, use `None` for no limit.

        >>> ua.max_response_size = 16 * 1024 * 1024
        """

        self.name = name
        """Value for the `User-Agent` header.

        >>> ua.name = 'My Crawler 1.0'
        """

        verify = _verify(ca, cert, key, insecure)
        transport = httpx2.AsyncHTTPTransport(uds=uds, verify=verify) if uds is not None else None
        self._client = httpx2.AsyncClient(
            base_url=base_url,
            proxy=proxy,
            timeout=httpx2.Timeout(timeout, connect=connect_timeout),
            transport=transport,
            verify=verify,
        )
        # The cookie jar of httpx2 cannot be skipped for a single request, so it is disabled with an empty allow-list,
        # and we use our own
        self._client.cookies.jar.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))
        self._cookies = httpx2.Cookies()
        self._cookies.jar.set_policy(_CookiePolicy(self._cookies.jar))
        if cookies:
            self._client.event_hooks = {'request': [self._send_cookies], 'response': [self._store_cookies]}
        if client_debug():
            debug_client(self._client)

    async def __aenter__(self) -> 'UserAgent':
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close all connections.

        >>> await ua.aclose()
        """
        await self._client.aclose()

    @overload
    def add_hook(self, name: Literal['request'], fn: Callable[['UserAgent', RequestOptions], Any]) -> None: ...

    @overload
    def add_hook(self, name: Literal['websocket'], fn: Callable[['UserAgent', WebSocketOptions], Any]) -> None: ...

    def add_hook(self, name: UserAgentHook, fn: Callable[['UserAgent', Any], Any]) -> None:
        """Add a `request` or `websocket` hook, it gets the user agent and the options, which it can modify.

        >>> async def add_token(ua, options):
        ...     options.headers['Authorization'] = 'Bearer s3cret'
        >>> ua.add_hook('request', add_token)
        """
        self.hooks.add_hook(name, fn)

    def clear_cookies(self) -> None:
        """Forget all cookies.

        >>> ua.clear_cookies()
        """
        self._cookies.clear()

    async def delete(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform a `DELETE` request, takes the same options as `request`.

        >>> res = await ua.delete('https://example.com/user/23')
        """
        return await self.request('DELETE', url, **options)

    async def get(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform a `GET` request, takes the same options as `request`.

        >>> res = await ua.get('https://example.com', headers={'Accept': '*/*'}, query={'q': 'mojo'})
        >>> body = await res.text()
        """
        return await self.request('GET', url, **options)

    async def head(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform a `HEAD` request, takes the same options as `request`.

        >>> res = await ua.head('https://example.com')
        >>> size = res.get('Content-Length')
        """
        return await self.request('HEAD', url, **options)

    async def options(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform an `OPTIONS` request, takes the same options as `request`.

        >>> res = await ua.options('https://example.com')
        >>> methods = res.get('Allow')
        """
        return await self.request('OPTIONS', url, **options)

    async def patch(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform a `PATCH` request, takes the same options as `request`.

        >>> res = await ua.patch('https://example.com/user/23', json={'name': 'sri'})
        """
        return await self.request('PATCH', url, **options)

    async def post(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform a `POST` request, takes the same options as `request`.

        >>> res = await ua.post('https://example.com/user', json={'name': 'sri'})
        >>> res = await ua.post('https://example.com/login', form={'user': 'sri', 'password': 's3cret'})
        """
        return await self.request('POST', url, **options)

    async def put(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform a `PUT` request, takes the same options as `request`.

        >>> res = await ua.put('https://example.com/user/23', json={'name': 'sri'})
        """
        return await self.request('PUT', url, **options)

    async def query(self, url: str, **options: Unpack[RequestKwargs]) -> UserAgentResponse:
        """Perform a `QUERY` request, takes the same options as `request`.

        >>> res = await ua.query('https://example.com/users', json={'name': 'sri'})
        """
        return await self.request('QUERY', url, **options)

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        query: Query | None = None,
        body: str | bytes | AsyncIterable[bytes] | None = None,
        json: Any = UNSET,
        yaml: Any = UNSET,
        form: Query | None = None,
        files: Mapping[str, FileUpload] | None = None,
        auth: str | None = None,
        stream: bool = False,
        with_jar: bool = True,
    ) -> UserAgentResponse:
        """Perform an HTTP request.

        The body is read lazily if `stream` is enabled, and the cookie jar is not used if `with_jar` is disabled.
        Connection errors raise `UserAgentError`, but responses with error status codes do not.

        >>> res = await ua.request('POST', '/search', form={'q': 'mojo'}, headers={'Accept': 'application/json'})
        >>> res = await ua.request('PUT', '/file', body=b'Hello World!', auth='sri:s3cret')
        >>> res = await ua.request('POST', '/upload', form={'title': 'Hi'}, files={'file': Path('test.txt')})

        Stream a large response.

        >>> res = await ua.request('GET', '/large.bin', stream=True)
        >>> async for chunk in res:
        ...     print(len(chunk))
        """
        options = RequestOptions(
            method=method.upper(), url=url, headers=dict(headers or {}), query=query,
            body=body.encode() if isinstance(body, str) else body, json=json, yaml=yaml, form=form, files=files,
            auth=auth, stream=stream, with_jar=with_jar,
        )  # fmt: skip
        await self.hooks.run_hook('request', self, options)

        request_headers = self._headers(options)
        extensions = {_WITH_JAR: options.with_jar}
        content: bytes | AsyncIterable[bytes] | None = options.body
        data: dict[str, Any] | None = None
        files_data: dict[str, tuple[str, bytes | BinaryIO] | tuple[str, bytes | BinaryIO, str]] | None = None
        handles: list[BinaryIO] = []
        response: httpx2.Response | None = None
        try:
            if options.json is not UNSET:
                content = _json.dumps(options.json).encode()
                request_headers.setdefault('Content-Type', 'application/json')
            elif options.yaml is not UNSET:
                content = yaml_dump(options.yaml).encode()
                request_headers.setdefault('Content-Type', 'text/yaml')
            elif options.files is not None:
                # Generated together with the boundary
                request_headers.pop('Content-Type', None)
                data = _form_data(options.form)
                files_data = {name: await _file(upload, handles) for name, upload in options.files.items()}
            elif options.form is not None:
                data = _form_data(options.form)

            # Streamed content cannot be sent again for redirects, but files can, httpx2 rewinds them for every attempt
            # (like Perl's Mojo::Asset::File)
            replay: dict[str, Any] | None = None
            if not isinstance(content, AsyncIterable):
                replay = {'content': content, 'data': data, 'files': files_data}
            request = self._client.build_request(
                options.method, options.url, params=_query(options.query), headers=request_headers, content=content,
                data=data, files=files_data, extensions=extensions,
            )  # fmt: skip
            response = await self._client.send(request, stream=True)
            for _ in range(self.max_redirects):
                if (redirect := _redirect(request, response, replay)) is None:
                    break
                await response.aclose()
                request = self._client.build_request(**redirect, extensions=extensions)
                response = await self._client.send(request, stream=True)
        except (httpx2.HTTPError, httpx2.InvalidURL) as error:
            # Redirects to an invalid URL
            if response is not None:
                await response.aclose()
            raise UserAgentError(str(error)) from error
        finally:
            # The request has been sent completely once the response headers have arrived
            for handle in handles:
                handle.close()

        res = UserAgentResponse(response)
        res.max_message_size = self.max_response_size
        if not options.stream:
            try:
                # Large responses go to a temporary file, and are only read into memory when needed
                await res._spool_body()  # pyright: ignore[reportPrivateUsage]
            except BaseException:
                # Do not leave the connection open, like for responses that are too large
                await res.close()
                raise
        return res

    @asynccontextmanager
    async def websocket(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        query: Query | None = None,
        json: bool = False,
        protocols: list[str] | None = None,
        auth: str | None = None,
        with_jar: bool = True,
    ) -> AsyncGenerator[WebSocket]:
        """Open a WebSocket connection.

        >>> async with ua.websocket('wss://example.com/echo') as ws:
        ...     await ws.send('Hello!')
        ...     print(await ws.receive())
        """
        options = WebSocketOptions(
            url=url, headers=dict(headers or {}), query=query, json=json, protocols=protocols or [], auth=auth,
            with_jar=with_jar,
        )  # fmt: skip
        await self.hooks.run_hook('websocket', self, options)

        request_headers = self._headers(options)
        # Only the scheme, like Perl's Mojo::UserAgent::Transactor
        ws_url = re.sub(r'^ws(s?)://', r'http\1://', options.url, flags=re.IGNORECASE)
        try:
            async with self._client.websocket(
                ws_url, params=_query(options.query), headers=request_headers, subprotocols=options.protocols or None,
                extensions={_WITH_JAR: options.with_jar},
            ) as session:  # fmt: skip
                ws = _ClientWebSocket(session, json_mode=options.json)
                try:
                    yield ws
                finally:
                    if not ws.is_closed:
                        await ws.close()
        except (httpx2.HTTPError, httpx2.InvalidURL) as error:
            raise UserAgentError(str(error)) from error
        except WebSocketUpgradeError as error:
            raise UserAgentError(f'WebSocket handshake failed with status {error.response.status_code}') from error

    def _headers(self, options: RequestOptions | WebSocketOptions) -> httpx2.Headers:
        headers = httpx2.Headers(options.headers)
        headers.setdefault('User-Agent', self.name)
        if options.auth is not None:
            headers.setdefault('Authorization', 'Basic ' + base64.b64encode(options.auth.encode()).decode())
        return headers

    async def _send_cookies(self, request: httpx2.Request) -> None:
        if request.extensions[_WITH_JAR]:
            self._cookies.set_cookie_header(request)

    async def _store_cookies(self, response: httpx2.Response) -> None:
        if response.request.extensions[_WITH_JAR]:
            self._cookies.extract_cookies(response)


class _ClientWebSocket(WebSocket):
    """WebSocket connection of the user agent, with the same API as server-side connections."""

    def __init__(self, session: AsyncWebSocketSession, *, json_mode: bool) -> None:
        self._session = session
        self._fragments: list[str | bytes] = []
        super().__init__(self._receive_event, self._send_event, json_mode=json_mode)
        self.protocol = session.subprotocol

    async def _receive_event(self) -> dict[str, Any]:
        while True:
            try:
                event = await self._session.receive()
            except WebSocketDisconnect as error:
                return {'type': 'websocket.disconnect', 'code': error.code or 1005, 'reason': error.reason or ''}
            except WebSocketNetworkError:
                return {'type': 'websocket.disconnect', 'code': 1006}
            if isinstance(event, wsproto.events.CloseConnection):
                return {'type': 'websocket.disconnect', 'code': event.code, 'reason': event.reason or ''}
            if isinstance(event, wsproto.events.Message):
                self._fragments.append(event.data)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
                if not event.message_finished:
                    continue
                fragments, self._fragments = self._fragments, []
                if isinstance(event, wsproto.events.TextMessage):
                    return {'type': 'websocket.receive', 'text': ''.join(p for p in fragments if isinstance(p, str))}
                return {'type': 'websocket.receive', 'bytes': b''.join(p for p in fragments if isinstance(p, bytes))}

    async def _send_event(self, message: Any) -> None:
        if message['type'] == 'websocket.close':
            await self._session.close(message.get('code', 1000), message.get('reason') or None)
        elif 'bytes' in message:
            await self._session.send_bytes(message['bytes'])
        else:
            await self._session.send_text(message['text'])


class _CookiePolicy(http.cookiejar.DefaultCookiePolicy):
    """Cookie policy that only allows secure cookies to be set and replaced with HTTPS (RFC 6265bis, section 5.7)."""

    def __init__(self, jar: http.cookiejar.CookieJar) -> None:
        super().__init__()
        self._jar = jar

    @override
    def set_ok(self, cookie: http.cookiejar.Cookie, request: urllib.request.Request) -> bool:
        if not super().set_ok(cookie, request):
            return False
        if request.type in ('https', 'wss'):
            return True
        return not cookie.secure and not any(_is_shadowing(cookie, old) for old in self._jar if old.secure)


def _is_shadowing(cookie: http.cookiejar.Cookie, old: http.cookiejar.Cookie) -> bool:
    if cookie.name != old.name or old.is_expired():
        return False
    # Subdomains too, because they would receive both cookies
    domain, old_domain = '.' + cookie.domain.lstrip('.'), '.' + old.domain.lstrip('.')
    if not domain.endswith(old_domain) and not old_domain.endswith(domain):
        return False
    return cookie.path == old.path or cookie.path.startswith(old.path.rstrip('/') + '/')


def _redirect(
    request: httpx2.Request, response: httpx2.Response, replay: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Build the follow-up request for a redirect.

    `301`, `302` and `303` turn into `GET` without a body, while `307` and `308` repeat the request (unless the body was
    streamed), and credentials are never forwarded.
    """
    status = response.status_code
    if status not in (301, 302, 303, 307, 308) or (location := response.headers.get('Location')) is None:
        return None
    headers = httpx2.Headers(request.headers)
    for name in ('Authorization', 'Cookie', 'Host', 'Proxy-Authorization', 'Referer'):
        headers.pop(name, None)
    url = response.url.join(location)
    if status in (307, 308):
        # Streamed content cannot be sent again, like in Perl's Mojo::UserAgent::Transactor
        if replay is None:
            return None
        return {'method': request.method, 'url': url, 'headers': headers, **replay}
    for name in [name for name in headers if name.lower().startswith('content-')]:
        headers.pop(name)
    return {'method': 'HEAD' if request.method == 'HEAD' else 'GET', 'url': url, 'headers': headers}


def _verify(ca: str | None, cert: str | None, key: str | None, insecure: bool) -> ssl.SSLContext | bool:
    if cert is None and ca is None:
        return not insecure
    context = ssl.create_default_context(cafile=ca)
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    if cert is not None:
        context.load_cert_chain(cert, key)
    return context


async def _file(
    upload: FileUpload, handles: list[BinaryIO]
) -> tuple[str, bytes | BinaryIO] | tuple[str, bytes | BinaryIO, str]:
    if not isinstance(upload, Path):
        return upload
    # Streamed from disk instead of being read into memory, closed by the caller once the request has been sent.
    # shortcut: httpx2 reads 64KiB chunks with blocking calls in the event loop, use a thread if that ever matters
    handle = await asyncio.to_thread(upload.open, 'rb')
    handles.append(handle)
    return upload.name, handle


def _form_data(form: Query | None) -> dict[str, Any] | None:
    if form is None:
        return None
    if isinstance(form, Params):
        result: dict[str, list[str]] = {}
        for name, value in form:
            result.setdefault(name, []).append(value)
        return result
    return dict(form)


def _query(query: Query | None) -> httpx2.QueryParams | None:
    if query is None:
        return None
    if isinstance(query, Params):
        return httpx2.QueryParams(list(query))
    # Lists become repeated values and "None" removes a value, like in Perl's Mojo::URL
    return httpx2.QueryParams({name: value for name, value in query.items() if value is not None})
