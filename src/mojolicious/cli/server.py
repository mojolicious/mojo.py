"""Start the application with the built-in web server."""

import argparse
import asyncio
import os
import socket
import ssl
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, unquote, urlsplit

import uvicorn

from mojolicious.debug import server_debug
from mojolicious.logger import LEVELS

if TYPE_CHECKING:
    from mojolicious.app import App

description = 'Start application with web server'

CERTS = Path(__file__).parent.parent / 'resources' / 'certs'


@dataclass(slots=True, frozen=True)
class Listen:
    """Location to listen on.

    Can be a location like `http://*:3000`, `https://127.0.0.1:443?cert=a.crt&key=a.key`, `http+unix:///tmp/app.sock` or
    `http://*?fd=3`. Client certificates can be required with `https://*:443?ca=ca.crt&verify=1`.
    """

    host: str = '0.0.0.0'
    port: int = 3000
    uds: str | None = None
    fd: int | None = None
    tls: bool = False
    cert: str | None = None
    key: str | None = None
    ca: str | None = None
    verify: bool = False

    @classmethod
    def parse(cls, url: str) -> 'Listen':
        """Parse a listen location."""
        parts = urlsplit(url.replace('://*', '://0.0.0.0', 1))
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
        if parts.scheme not in ('http', 'https', 'http+unix'):
            raise ValueError(f'Unsupported listen location "{url}"')
        tls = parts.scheme == 'https'
        return cls(
            host=parts.hostname or '0.0.0.0',
            port=parts.port if parts.port is not None else 3000,
            uds=unquote(parts.netloc) if parts.scheme == 'http+unix' else None,
            fd=int(query['fd']) if 'fd' in query else None,
            tls=tls,
            cert=query.get('cert', str(CERTS / 'development.crt')) if tls else None,
            key=query.get('key', str(CERTS / 'development.key')) if tls else None,
            ca=query.get('ca'),
            verify=query.get('verify') == '1',
        )

    @property
    def url(self) -> str:
        """URL the application is available at."""
        if self.uds is not None:
            return f'http+unix://{self.uds}'
        host = '127.0.0.1' if self.host == '0.0.0.0' else f'[{self.host}]' if ':' in self.host else self.host
        return f'{"https" if self.tls else "http"}://{host}:{self.port}/'

    def bind(self) -> socket.socket:
        """Create a listen socket."""
        if self.fd is not None:
            return socket.socket(fileno=self.fd)
        if self.uds is not None:
            # Only stale sockets, so a typo in the path cannot delete a regular file (like Perl's Mojo::IOLoop::Server)
            if Path(self.uds).is_socket():
                Path(self.uds).unlink()
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            address: str | tuple[str, int] = self.uds
        else:
            sock = socket.socket(socket.AF_INET6 if ':' in self.host else socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            address = (self.host, self.port)
        try:
            sock.bind(address)
        except OSError:
            sock.close()
            raise
        return sock

    def tls_settings(self) -> dict[str, Any]:
        """Get uvicorn settings for TLS."""
        if not self.tls:
            return {}
        settings: dict[str, Any] = {'ssl_certfile': self.cert, 'ssl_keyfile': self.key, 'ssl_ca_certs': self.ca}
        if self.verify:
            settings['ssl_cert_reqs'] = ssl.CERT_REQUIRED
        return settings


def parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    p = argparse.ArgumentParser(prog='server', description=description)
    p.add_argument('-l', '--listen', action='append', metavar='URL',
                   help='One or more locations to listen on, defaults to "http://*:3000"')  # fmt: skip
    p.add_argument('-L', '--level', choices=list(LEVELS), help='Log level for the application')
    p.add_argument('-p', '--proxy', action='store_true', help='Trust X-Forwarded-For and X-Forwarded-Proto headers')
    p.add_argument('--root-path', default='', metavar='PATH',
                   help='Path prefix the application is served under by a reverse proxy, like "/myapp"')  # fmt: skip
    p.add_argument('-r', '--reload', action='store_true', help='Restart the server when files change')
    p.add_argument('-w', '--workers', type=int, default=1, help='Number of worker processes')
    p.add_argument('--requests', type=int, metavar='N', help='Maximum number of requests per worker before restarting')
    p.add_argument('--graceful-timeout', type=int, metavar='SECONDS', help='Timeout for graceful shutdown')
    p.add_argument('--keep-alive-timeout', type=int, default=5, metavar='SECONDS', help='Keep-alive timeout')
    p.add_argument('--max-websocket-size', type=int, default=262144, metavar='BYTES',
                   help='Maximum WebSocket message size')  # fmt: skip
    return p


async def run(app: 'App', args: list[str]) -> None:
    """Start the server."""
    options = parser().parse_args(args)
    if options.level is not None:
        app.log.setLevel(LEVELS[options.level])
        # Worker processes import the application again
        os.environ['MOJO_LOG_LEVEL'] = options.level
    try:
        listen = [Listen.parse(url) for url in options.listen or ['http://*:3000']]
    except ValueError as error:
        raise SystemExit(str(error)) from error
    # Without a supervisor process the server would just stop after the last request
    if options.requests is not None and options.workers < 2:
        raise SystemExit('--requests can only be used with --workers')

    settings: dict[str, Any] = {
        'forwarded_allow_ips': '*' if options.proxy else None,
        # Uvicorn would otherwise trust forwarded headers from localhost, like a reverse proxy that passes them through
        'proxy_headers': options.proxy,
        'http': 'mojolicious.debug:DebugHTTPProtocol' if server_debug() else 'auto',
        'limit_max_requests': options.requests,
        'log_level': 'warning',
        'root_path': options.root_path,
        'timeout_graceful_shutdown': options.graceful_timeout,
        'timeout_keep_alive': options.keep_alive_timeout,
        'ws': 'websockets-sansio',
        'ws_max_size': options.max_websocket_size,
    }

    # Multiple processes need to import the application again, the supervisor blocks until shutdown
    if options.reload or options.workers > 1:
        if len(listen) > 1:
            raise SystemExit('Only one location can be used with --reload or --workers')
        location = listen[0]
        print(f'Web application available at {location.url}', file=sys.stderr)
        uvicorn.run(
            _import_string(app), workers=options.workers, reload=options.reload, reload_dirs=[str(app.home)],
            host=location.host, port=location.port, uds=location.uds, fd=location.fd, **location.tls_settings(),
            **settings,
        )  # fmt: skip
        return

    await serve(app, listen, settings)


async def serve(app: 'App', listen: list[Listen], settings: Mapping[str, Any]) -> None:
    """Serve the application on all locations, locations with different TLS settings need their own server."""
    groups: dict[tuple[Any, ...], list[Listen]] = {}
    for location in listen:
        groups.setdefault(tuple(location.tls_settings().items()), []).append(location)

    servers: list[tuple[uvicorn.Server, list[socket.socket]]] = []
    for tls, locations in groups.items():
        sockets = [location.bind() for location in locations]
        servers.append((uvicorn.Server(uvicorn.Config(app, **dict(tls), **settings)), sockets))
        for location in locations:
            print(f'Web application available at {location.url}', file=sys.stderr)

    try:
        await asyncio.gather(*(server.serve(sockets=sockets) for server, sockets in servers))
    finally:
        for location in listen:
            if location.uds is not None and Path(location.uds).is_socket():
                Path(location.uds).unlink()

    # Application startup failed
    if not all(server.started for server, _ in servers):
        raise SystemExit(1)


def _import_string(app: 'App') -> str:
    main = sys.modules.get('__main__')
    if main is None or getattr(main, '__file__', None) is None:
        raise SystemExit('Cannot determine how to import the application')
    for name, value in vars(main).items():
        if value is app:
            sys.path.insert(0, str(Path(main.__file__ or '').parent))
            return f'{Path(main.__file__ or "").stem}:{name}'
    raise SystemExit('Cannot find the application object in the main module')
