
# Changelog

## v0.0.7 (unreleased)

### Bug Fixes

  * Fixed a security issue where clients could choose their own IP address with the `X-Forwarded-For` header, if the
    server was started with `--proxy`.
  * Fixed `dom.replace_content()` losing content if it was the element itself or one of its ancestors.
  * Fixed the login form in the Growing guide to not send passwords in the URL.

## v0.0.6 (2026-12-27)

### Features

  * Added WebSocket subprotocol negotiation with `ctx.accept(protocols=['v2.chat', 'v1.chat'])`, the first one that has
    also been requested by the client is selected.
  * Added the `with_jar` option to `UserAgent` requests and WebSocket connections, to not use the cookie jar for a single
    request.
  * Added descriptions for all attributes, and examples for almost all methods, to the API reference.

### Incompatible Changes

  * Replaced the `protocol` argument of `ctx.accept()` with `protocols`, subprotocols that have not been requested by the
    client are no longer sent.
  * Slashes in placeholder values are now escaped by `ctx.url_for()`, except for wildcard placeholders. `Route.render()`
    and `Pattern.render()` now return escaped paths.
  * Requests with `.` and `..` path segments now get a `400` response.
  * Static files are only served for canonical paths, and no longer for paths like `/static//app.css` and
    `/static/app.css/`.
  * `Authorization` headers now take precedence over the `auth` option of `UserAgent`.
  * `app.ua` and `ctx.ua` now keep cookies, like in Mojolicious and mojo.js. Use `with_jar=False` for requests made for
    a specific user, the proxy helpers do that by default.

### Bug Fixes

  * Fixed a security issue where placeholder values were not escaped, so user input like `../admin` could make
    `ctx.url_for()` generate links to a different resource.
  * Fixed a security issue where paths with `.` and `..` segments reached the application, so access checks could be
    bypassed.
  * Fixed a security issue in the static file server where paths that are not canonical, like
    `/static//admin/secret.txt`, were served, so access checks could be bypassed.
  * Fixed a security issue where long paths could block the server for a very long time, if multiple placeholders in a
    route were followed by one with a type, or a relaxed or wildcard placeholder, like `/<a>-<b>-<c>-<d:num>`.
  * Fixed `ctx.url_for()` not escaping the base path of mounted applications.
  * Fixed exceptions like `HTTPError(403)` always denying WebSocket handshakes with a `500` response.
  * Fixed `UserAgent` sending headers like `content-type` and `user-agent` twice, if they were not capitalized like the
    defaults.
  * Fixed `UserAgent` sending uploads without a boundary, if there was a custom `Content-Type` header.
  * Fixed unencrypted responses being able to set and replace secure cookies of `UserAgent`.
  * Fixed the content of `<iframe>`, `<noembed>`, `<noframes>` and `<xmp>` elements not being parsed as text.
  * Fixed `tags.label_for()` not adding the class `field-with-error` to labels of fields that failed validation.
  * Fixed `tags.datetime_field()` to use the type `datetime-local`, browsers do not support `datetime`.
  * Fixed `If-Modified-Since` headers with very large numbers resulting in a `500` response with Python 3.12.

## v0.0.5 (2026-12-25)

### Features

  * Redesigned the exception and not found pages for development mode, with a dark mode, a filter for routes, a more
    readable stack trace, and information about the session, the application, and the most recent log messages.

### Incompatible Changes

  * Encrypted sessions are now bound to the name of their cookie, like signed sessions. Existing encrypted sessions
    become invalid.
  * Quotes no longer protect semicolons in cookies, and commas no longer separate them, as described in RFC 6265.
  * Line breaks in headers, and semicolons in the name, domain and path of cookies now raise a `ValueError`.
  * Mounted Mojolicious applications now use the `mode` and log level of the application they are mounted into.
  * Routes added, renamed, or removed after the first lookup are no longer found by `ctx.url_for()`, routes are
    considered final once the application has started handling requests.
  * Server-Sent Events without data are now skipped by `parse_event()` and `res.sse()`, as described in the
    specification.
  * Errors from dependencies no longer leak into the API, invalid YAML in `yaml_config` and invalid JSON schemas now
    raise a `ValueError`, and views outside of the view directories a `LookupError`.

### Bug Fixes

  * Fixed a security issue where a single request with a large `Cookie` header could block the server for many seconds.
  * Fixed a security issue where routes with three or more placeholders in the same path segment, like `/<a>-<b>-<c>`,
    could block the server for a very long time.
  * Fixed a security issue where `ctx.url_for()` could generate URLs for a different host from request paths like
    `//example.com/foo`.
  * Fixed a security issue where Mojolicious applications mounted into an application in production mode could still
    show the exception page for development mode.
  * Fixed line numbers of exceptions in templates, the exception page now shows the template for them.
  * Fixed control characters in log messages not being escaped.
  * Fixed `Proxy-Authorization` headers being forwarded when following redirects.
  * Fixed invalid URLs and redirects to invalid URLs not raising a `UserAgentError`.
  * Fixed `ctx.proxy_request()` and friends leaking the upstream connection after exceptions in `send:before` hooks.
  * Fixed cookies in more than one `Cookie` header, which are common with HTTP/2.
  * Fixed `:has()` matching the element itself and elements outside of the scope, and `:is()` and `:not()` not matching
    ancestors outside of the searched element.
  * Fixed DOCTYPE, CDATA and processing instructions not ending at the first `>` in HTML, and nested `ruby` elements
    with optional end tags.
  * Fixed performance issues when parsing Server-Sent Events, `If-None-Match` headers, and HTML with many incomplete
    tags or DOCTYPE declarations, as well as with many CSS selectors and `DOM` methods.
  * Fixed YAML request bodies of `UserAgent` sorting keys and escaping Unicode characters, they now match
    `ctx.render(yaml=...)`.
  * Fixed invalid dates in YAML request bodies resulting in a `500` response instead of a `400`.

## v0.0.4 (2026-12-08)

### Features

  * Added `ctx.on_finish()`, to register functions that get called once the response has been sent or the client has
    disconnected.
  * Added `[]` access to `Headers` and `Params`, like `ctx.req.headers['Accept']` and `ctx.req.query['page']`.
  * Added type checked options for the request methods of `UserAgent` and `TestUserAgent`.
  * Added type annotations for all default helpers, so IDEs can complete them, and plugins replacing helpers know the
    signatures to keep.
  * Added type checked options for `app.plugin()`, `app.middleware()`, `ctx.set_signed_cookie()`,
    `ctx.render_to_string()`, and `include()`, as well as typed built-in conditions, validation checks and filters,
    and user agent hooks.

### Incompatible Changes

  * Removed `EventEmitter`, `ctx.on('finish', fn)` has been replaced with `ctx.on_finish(fn)`, and WebSocket `message`
    and `close` events as well as `ws.listen()` have been removed in favor of `async for message in ws`,
    `ws.close_code` and `ws.close_reason`.
  * Unknown hook names now raise a `ValueError`, to catch typos.
  * Renamed `v.param()` and `v.every_param()` to `v.get()` and `v.get_all()`, for consistency with `Params`.
  * Conditions are now keyword arguments, `route.requires('host', r'...')` has been replaced with
    `route.requires(host=r'...')`, and unknown conditions raise a `LookupError` when the route is defined.
  * Renamed `Params.remove_empty()` to `Params.without_empty()`, since it returns a copy.

## v0.0.3 (2026-12-06)

### Features

  * Added `cookies` option to `UserAgent`, to disable the cookie jar.
  * Added `app.middleware()` to wrap applications with ASGI middleware, which works with all commands, tests, and ASGI
    servers.
  * Added `mojolicious.asgi.Lifespan`, to start Mojolicious applications mounted into other frameworks.
  * Added `Pattern.describe()`, the `routes` command and the debug page use it to show regular expressions.
  * Added ASGI recipes to the Cookbook, for middleware, mounting ASGI and WSGI applications, and embedding into other
    frameworks, and a recipe for proxies.

### Bug Fixes

  * Fixed `ctx.url_for()`, `tags.link_to()` and similar helpers raising an exception for URLs like `mailto:a@b.c`,
    `tel:123` and `#top`. All URLs with a scheme, protocol relative URLs and fragments are now used as they are, like
    in Perl.
  * Fixed a cross-site scripting vulnerability in `DOM.new_tag()` and all tag helpers, attribute names from user input,
    like keys of the `data` option, could inject markup. Invalid tag and attribute names now raise `ValueError`.
  * Fixed CSS selectors with `+`, `~`, `:nth-child()` and similar pseudo-classes being quadratic, they took many
    seconds for elements with thousands of siblings.
  * Fixed the static file server answering invalid `Range` headers like `bytes=-` with a partial response, they are now
    ignored. Responses with status `416` now include a `Content-Range` header.
  * Added a `README.md` with production commands to applications generated by `create-full-app`, and production mode
    to the ASGI server examples in the Cookbook, without it error pages show stack traces and source code.

  * Fixed `app.ua`, `ctx.ua` and the proxy helpers sharing cookies between requests of different users, upstream
    cookies could leak from one user to another. The shared user agent does not keep cookies anymore.
  * Fixed quoted cookie values containing commas or semicolons, like `theme="dark,blue"`, being cut off.
  * Fixed broken `multipart/form-data` request bodies resulting in a `500` server error, they now result in a `400`.
  * Fixed invalid JSON and YAML request bodies resulting in a `500` server error, they now result in a `400`. The user
    agent raises `UserAgentError` for invalid response bodies.
  * Fixed Server-Sent Events responses staying open until the client disconnects, when the action raises an exception
    after the first event.
  * Fixed `ctx.url_with()` dropping repeated query parameters, like the first value of `?tag=a&tag=b`. Replaced
    parameters are now appended at the end, like in Perl.
  * Fixed Jinja views being checked for changes on every render outside of development mode.
  * Fixed a path traversal vulnerability in the static file server on Windows, paths with drive letters like
    `/static/C:/Windows/win.ini` could be used to read any file.
  * Fixed `HEAD` requests to Server-Sent Events and other streaming responses leaving the action running until the
    client disconnected.
  * Fixed exceptions in the exception page not being logged.
  * Fixed form parsing errors being ignored when the form was requested again, which resulted in partial forms.
  * Fixed `get` command crashing on headers without a `:`, they are now ignored like in Perl.
  * Fixed `app.test_ua()` waiting 10 seconds and leaving a thread behind when the application failed to start, errors
    from `app:start`, `server:start`, `app:stop` and `server:stop` hooks are now raised as they are, like in mojo.js.
  * Fixed `app.test_ua()` leaving a thread behind after `close()`.
  * Fixed the user agent sending lists in `query` values as Python strings, they now become repeated parameters, and
    `None` values are left out, like in Perl.
  * Fixed capture groups in placeholder constraints and types shifting the values of other placeholders, they are now
    allowed.
  * Fixed mounted ASGI applications, like FastAPI or Starlette, not receiving lifespan events, so their startup code
    never ran.
  * Fixed the application generated by `mojolicious create-lite-app` fetching any URL its WebSocket received, it now
    just sends a welcome message, like in mojo.js.
  * Added a log message for cookies bigger than 4KiB, which browsers ignore.
  * Large dynamic responses are now compressed in a thread, so they do not block other requests.
  * Fixed the `server` command trusting `X-Forwarded-For` and `X-Forwarded-Proto` headers from localhost without the
    `--proxy` option, which allowed clients behind a local reverse proxy to fake their IP address.
  * Fixed views added while the application is running not being found in development mode, like in Perl.
  * Fixed invalid JSON messages in WebSocket JSON mode being logged as server errors and closing the connection with
    `1011`, they now close it with `1007`.
  * Fixed files uploaded with the user agent being read into memory twice, they are now streamed from disk and sent
    again for `307` and `308` redirects, like in Perl.
  * Fixed `HEAD` requests with the user agent failing with "Maximum response size exceeded" for large resources.
  * Fixed the `server` command deleting regular files at the path of a UNIX domain socket, now only stale sockets are
    replaced, like in Perl.
  * Fixed inline JSON schemas being compiled again for every `ctx.schema()` call, they are now cached, like in mojo.js.
  * Fixed too deeply nested JSON and YAML request bodies resulting in a `500` server error, they now result in a `400`,
    and WebSocket messages in JSON mode close the connection with `1007`, like other invalid data.
  * Fixed the `-L` option of the `server` command being ignored by worker processes with `--workers` and `--reload`.
  * Fixed request bodies that exceed the maximum message size while a streaming response is running, continuing with
    later chunks before failing with `413`, nothing after the limit is kept anymore, like in Perl.
  * Fixed nested helpers like `ctx.tags.*` being bound again for every request, the methods are now shared, like in
    mojo.js, which makes rendering views faster.
  * Fixed `ctx.url_for()`, `ctx.url_for_file()` and `ctx.url_for_asset()` not escaping paths, so redirects to paths
    with non-ASCII characters resulted in a `500` server error. Paths are now escaped like in Perl.
  * Fixed `ctx.is_fresh()` failing with a `500` server error for `last_modified` values without time zone.
  * Fixed `_method` values containing `:` being able to change the routes cached for other paths.
  * Fixed the proxy helpers sending `Content-Length: 0` for `HEAD` requests, the upstream headers are used now.
  * Fixed `ctx.is_fresh()` using `If-Modified-Since` when `If-None-Match` was present but no `etag` was passed.
  * Fixed popular routes being evicted from the routing cache by many distinct paths, like `/user/:id` with many ids,
    the least recently used entries are removed first now.

### Incompatible Changes

  * Removed `app.router.find()`, use `app.router.lookup()` instead.
  * Removed `Params.is_empty`, use `not params` instead.

## v0.0.2 (2026-12-05)

### Features

  * Added support for `MOJO_SERVER_DEBUG` and `MOJO_CLIENT_DEBUG` environment variables, to show everything the web
    server and user-agent send and receive.
  * Added a log message reminding developers to change the default secret passphrase.
  * Added `ctx.req.max_form_parts` to limit the number of form fields and uploads (1000 by default), so small requests
    with many tiny fields cannot use large amounts of memory and CPU.
  * Added `res.save()` and `ctx.req.save()` to save message bodies to a file without reading them into memory.
  * User agent responses larger than 1 MiB are now kept in a temporary file until their body is needed, so large
    downloads no longer use up to 2 GiB of memory.

### Bug Fixes

  * Fixed sessions with an `expiration` of `0` expiring right away, they now last until the browser is closed, and
    custom `expires` values being ignored, like in Perl and mojo.js.
  * Fixed closing or sending to a WebSocket connection that the client has already dropped resulting in an unhandled
    server error, closing is now a no-op and sending raises `WebSocketClosed` with code `1006`.
  * Fixed WebSocket URLs with `ws://` or `wss://` in the query string being changed by the user agent, only the scheme
    is replaced now, like in Perl.
  * Fixed `ctx.req.userinfo` not recognizing lowercase `basic` authentication, and matching `Basic` anywhere in the
    `Authorization` header.
  * Fixed an unknown `MOJO_LOG_LEVEL` value causing a bare `KeyError`, it now fails with a clear error message.
  * Fixed deeply nested markup making the HTML/XML parser quadratic, so a few hundred KiB could block the event loop
    for seconds, elements nested deeper than 512 levels are now added as siblings, like in browsers.
  * Fixed temporary files of partial uploads not being deleted right away when a request body is too large.
  * Fixed responses that already have a `Content-Encoding` header, like pre-compressed files, being compressed a second
    time.
  * Fixed `send:before` hooks and sessions that fail (like with values that cannot be serialized to JSON) resulting in
    a bare `500` response from the server and a misleading log message, the normal exception page is rendered now.
  * Fixed `Accept` header entries with `q=0` being treated as acceptable, they are now ignored like the RFC requires.
  * Fixed route names changing or routes being removed after the first lookup not being noticed by `url_for` and other
    helpers, and unknown names making the router rebuild its lookup index every time.
  * Fixed request bodies that were cut off by a client disconnect being treated as complete, reading them now fails
    with a `400` error instead.
  * Fixed `If-Modified-Since` dates without a time zone (`-0000`) causing a `500` error in the static file server.
  * Fixed `307` and `308` redirects of requests with file uploads or streamed bodies raising an `httpx2` exception in
    the user agent. Uploads are sent again now, and streamed bodies return the redirect response, like in Perl.
  * Fixed Server-Sent Events with invalid UTF-8 breaking `res.sse()`, they are skipped now, and large events no longer
    get copied over and over while they arrive.
  * Fixed a path traversal vulnerability in the static file server, where `/static//etc/passwd` served files outside of
    the public directories.
  * Fixed a crash with malformed quality values in `Accept-Encoding` headers.
  * Fixed `ctx.respond_to()` changing the status code of responses that had already been sent.
  * Fixed conditional `GET` requests to ignore `If-Modified-Since` when `If-None-Match` is present.
  * Fixed `ctx.write_sse()` to wait until events have been sent, so slow clients cannot make memory usage grow.
  * Fixed mounted applications not getting secrets and request size limits changed after mounting.
  * Fixed `ctx.proxy_get()` and friends leaking upstream connections for `HEAD` requests.
  * Fixed Server-Sent Events to only split text on SSE line breaks, and to reject line breaks in event types and ids.
  * Fixed an XSS vulnerability in the application generated by `mojolicious create-lite-app`.
  * Fixed `server -l http://*:0` to listen on a random port instead of port 3000.
  * Made gzip compression of responses about three times faster by using the default compression level.
  * Fixed the user agent leaving connections open when a response exceeds `max_response_size`.
  * Fixed streaming responses like Server-Sent Events not noticing that the client disconnected, when the request
    body was larger than 1 MiB and unread. Request bodies that are not read yet are now kept in a temporary file.
  * Fixed the HTML/XML parser taking quadratic time for text with many runaway `<` characters.
  * Fixed `ctx.send_file()` with `directory` responding with `500` instead of `404` for paths with NUL characters.
  * Fixed encrypted session cookies randomly failing to decrypt, the new cookie format uses standard base64 like
    mojo.js and invalidates existing encrypted sessions.
  * Fixed mounted applications getting the wrong path when it repeated the mount prefix, and not matching at all with
    `server --root-path`. Mounted ASGI applications now get the full path, like the ASGI specification requires.
  * Fixed a denial of service vulnerability where small gzip compressed request bodies could use a lot of memory.
  * Fixed `ctx.url_for()` not finding named routes added after the first URL had been generated.
  * Fixed a crash in the `num` validation check with very long numbers.
  * Fixed a crash with non-ASCII characters in the signature of session and signed cookies.
  * Fixed streaming responses losing the request body when they read it themselves, like `ctx.res.send(ctx.req)`.
  * Fixed `controller#action` routes with the action from a placeholder reaching private and imported functions of
    the controller module.
  * Fixed a vulnerability where values signed with `ctx.set_signed_cookie()` could be used as session cookies. The
    cookie name is now signed too, like in Perl Mojolicious, which invalidates existing signed cookies and sessions.
  * Fixed route conditions being ignored by the routing cache, and placeholder types not working, for routes generated
    before they were added to the router.
  * Fixed `ctx.validation()` getting very slow with many parameters.

## v0.0.1 (2026-12-05)

### Features

  * First release, an idiomatic Python port of the [Mojolicious](https://mojolicious.org) real-time web framework, built
    on ASGI and the design of [mojo.js](https://mojojs.org).
