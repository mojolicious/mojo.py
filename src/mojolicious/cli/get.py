"""Perform an HTTP request against the application or any URL."""

import argparse
import sys
from typing import TYPE_CHECKING

from mojolicious.user_agent import UserAgent
from mojolicious.user_agent.test import TestServer

if TYPE_CHECKING:
    from mojolicious.app import App

description = 'Perform HTTP request'


async def run(app: 'App', args: list[str]) -> None:
    """Perform a request, relative URLs go to the application, and print the response or extract elements with a CSS
    selector."""
    p = argparse.ArgumentParser(prog='get', description=description)
    p.add_argument('-b', '--body', help='Content to send with request')
    p.add_argument('-H', '--header', action='append', default=[], help='Additional HTTP header, like "Accept: */*"')
    p.add_argument('-k', '--insecure', action='store_true', help='Do not require a valid TLS certificate')
    p.add_argument('-r', '--redirect', action='store_true', help='Follow up to 10 redirects')
    p.add_argument('-v', '--verbose', action='store_true', help='Print response status and headers to STDERR')
    p.add_argument('-X', '--method', default='GET', help='HTTP method to use, defaults to "GET"')
    p.add_argument('url', help='Absolute URL or path relative to the application')
    p.add_argument('selector', nargs='?', help='CSS selector to extract elements from HTML responses')
    options = p.parse_args(args)

    headers = dict(header.split(':', 1) for header in options.header)
    headers = {name.strip(): value.strip() for name, value in headers.items()}
    max_redirects = 10 if options.redirect else 0

    server = None
    url: str = options.url
    if '://' not in url:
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

    if options.selector is None:
        sys.stdout.buffer.write(body)
        return
    from mojolicious.dom import DOM

    for element in DOM(body.decode(errors='replace')).find(options.selector):
        print(element)


async def _request(
    method: str, url: str, headers: dict[str, str], options: argparse.Namespace, max_redirects: int
) -> bytes:
    async with UserAgent(insecure=options.insecure, max_redirects=max_redirects) as ua:
        res = await ua.request(method, url, headers=headers, body=options.body)
        if options.verbose:
            print(f'HTTP/{res.http_version.removeprefix("HTTP/")} {res.status} {res.status_message}', file=sys.stderr)
            print(str(res.headers), end='', file=sys.stderr)
        return await res.buffer()
