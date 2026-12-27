"""Perform an HTTP request against the application or any URL."""

import argparse
import json
import re
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from mojolicious.dom import DOM
from mojolicious.user_agent import UserAgent
from mojolicious.user_agent.test import TestServer
from mojolicious.util import json_pointer

if TYPE_CHECKING:
    from mojolicious.app import App

description = 'Perform HTTP request'


async def run(app: 'App | None', args: list[str]) -> None:
    """Perform a request and print the response, or parts of it extracted with a CSS selector or JSON Pointer.

    Relative URLs go to the application. Without an application, URLs without a scheme default to HTTPS.

    Examples::

        $ python app.py get /
        $ mojolicious get mojolicious.org 'head > title' text
        $ mojolicious get mojolicious.org a attr href
        $ mojolicious get fastapi.metacpan.org/v1/author/SRI /name
    """
    p = argparse.ArgumentParser(prog='get', description=description)
    p.add_argument('-b', '--body', help='Content to send with request')
    p.add_argument('-H', '--header', action='append', default=[], help='Additional HTTP header, like "Accept: */*"')
    p.add_argument('-k', '--insecure', action='store_true', help='Do not require a valid TLS certificate')
    p.add_argument('-r', '--redirect', action='store_true', help='Follow up to 10 redirects')
    p.add_argument('-v', '--verbose', action='store_true', help='Print response status and headers to STDERR')
    p.add_argument('-X', '--method', default='GET', help='HTTP method to use, defaults to "GET"')
    p.add_argument('url', help='Absolute URL or path relative to the application')
    p.add_argument('selector', nargs='?', help='CSS selector for HTML responses, or JSON Pointer for JSON responses')
    p.add_argument('extract', nargs='*', metavar='text|all|attr NAME',
                   help='Print the text, all text, or an attribute of elements, instead of the elements')  # fmt: skip
    options = p.parse_args(args)
    if (extractor := _extractor(options.extract)) is None:
        p.error(f'unknown extractor "{" ".join(options.extract)}"')

    # Invalid headers are ignored, like in Perl
    headers: dict[str, str] = {}
    for header in options.header:
        if (match := re.match(r'^\s*([^:]+?)\s*:\s*(.*?)\s*$', header)) is not None:
            headers[match.group(1)] = match.group(2)
    max_redirects = 10 if options.redirect else 0

    server = None
    url: str = options.url
    if '://' not in url and app is None:
        url = 'https://' + url
    elif '://' not in url and app is not None:
        server = TestServer(app)
        server.start()
        url = server.url + ('/' + url.lstrip('/'))
    try:
        if server is not None:
            body = server.run(_request(options.method, url, headers, options, max_redirects))
        else:
            body = await _request(options.method, url, headers, options, max_redirects)
    finally:
        if server is not None:
            server.stop()

    selector: str | None = options.selector
    if selector is None:
        sys.stdout.buffer.write(body)
    elif selector.startswith('/'):
        exists, value = json_pointer(json.loads(body), selector)
        if exists:
            print(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    else:
        for element in DOM(body.decode(errors='replace')).find(selector):
            if (value := extractor(element)) is not None:
                print(value)


async def _request(
    method: str, url: str, headers: dict[str, str], options: argparse.Namespace, max_redirects: int
) -> bytes:
    async with UserAgent(insecure=options.insecure, max_redirects=max_redirects) as ua:
        res = await ua.request(method, url, headers=headers, body=options.body)
        if options.verbose:
            print(f'HTTP/{res.http_version.removeprefix("HTTP/")} {res.status} {res.status_message}', file=sys.stderr)
            print(str(res.headers), end='', file=sys.stderr)
        return await res.buffer()


def _extractor(extract: list[str]) -> Callable[[DOM], str | None] | None:
    match extract:
        case []:
            return str
        case ['text']:
            return lambda element: element.text()
        case ['all']:
            return lambda element: element.text(recursive=True)
        case ['attr', name]:
            return lambda element: element.attr.get(name)
        case _:
            return None
