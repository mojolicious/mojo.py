"""Built-in web server (HTTP, HTTPS, UNIX domain sockets, workers)."""

import asyncio
import os
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from mojolicious import UserAgent, UserAgentError
from mojolicious.cli.server import CERTS, Listen

from support.helpers import wait_for

APP = """
from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(text=f'Hello {ctx.req.protocol} {ctx.req.ip}')

{extra}
app.start()
"""

CERT_DIR = Path(__file__).parent / 'support' / 'certs'


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@pytest.fixture
def socket_dir():
    # UNIX socket paths are limited to about 100 characters, which tmp_path often exceeds
    with tempfile.TemporaryDirectory(prefix='mojo') as directory:
        yield directory


def port_open(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(('127.0.0.1', port)) == 0


def start(tmp_path: Path, *args: str, extra: str = '') -> subprocess.Popen[str]:
    script = tmp_path / 'app.py'
    script.write_text(APP.replace('{extra}', extra))
    return subprocess.Popen(
        [sys.executable, str(script), 'server', *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )


def stop(process: subprocess.Popen[str]) -> tuple[int, str]:
    process.send_signal(signal.SIGINT)
    _, err = process.communicate(timeout=15)
    return process.returncode, err


class TestListen:
    def test_parse(self):
        assert Listen.parse('http://*:8080') == Listen(host='0.0.0.0', port=8080)
        assert Listen.parse('http://*:8080').url == 'http://127.0.0.1:8080/'
        assert Listen.parse('http://[::1]:3000').url == 'http://[::1]:3000/'
        assert Listen.parse('http://127.0.0.1').port == 3000
        assert Listen.parse('http://127.0.0.1:0').port == 0
        assert Listen.parse('http://*?fd=3').fd == 3
        assert Listen.parse('http+unix://%2Ftmp%2Fapp.sock').uds == '/tmp/app.sock'
        assert Listen.parse('http+unix://%2Ftmp%2Fapp.sock').url == 'http+unix:///tmp/app.sock'

    def test_tls(self):
        listen = Listen.parse('https://*:443')
        assert listen.url == 'https://127.0.0.1:443/'
        assert listen.tls_settings() == {
            'ssl_certfile': str(CERTS / 'development.crt'),
            'ssl_keyfile': str(CERTS / 'development.key'),
            'ssl_ca_certs': None,
        }
        listen = Listen.parse('https://*:443?cert=/a.crt&key=/a.key&ca=/ca.crt')
        assert listen.tls_settings() == {'ssl_certfile': '/a.crt', 'ssl_keyfile': '/a.key', 'ssl_ca_certs': '/ca.crt'}
        assert Listen.parse('https://*:443?ca=/ca.crt&verify=1').tls_settings()['ssl_cert_reqs'] == ssl.CERT_REQUIRED

    def test_unsupported(self):
        with pytest.raises(ValueError, match='Unsupported listen location'):
            Listen.parse('ftp://*:21')

    @pytest.mark.skipif(sys.platform == 'win32', reason='UNIX domain sockets')
    def test_unix_socket_replaces_only_sockets(self, socket_dir: str):
        # Stale sockets from a previous run are replaced
        path = os.path.join(socket_dir, 'app.sock')
        Listen(uds=path).bind().close()
        Listen(uds=path).bind().close()

        # Regular files are never deleted, like in Perl's Mojo::IOLoop::Server
        file = Path(socket_dir) / 'important.txt'
        file.write_text('keep me')
        with pytest.raises(OSError):
            Listen(uds=str(file)).bind()
        assert file.read_text() == 'keep me'


@pytest.mark.skipif(sys.platform == 'win32', reason='UNIX domain sockets and SIGINT')
class TestServer:
    def test_http_https_and_unix_socket(self, tmp_path: Path, socket_dir: str):
        http, https = free_port(), free_port()
        sock = os.path.join(socket_dir, 'app.sock')
        process = start(
            tmp_path,
            '-l', f'http://127.0.0.1:{http}',
            '-l', f'https://127.0.0.1:{https}?cert={CERT_DIR / "server.crt"}&key={CERT_DIR / "server.key"}',
            '-l', f'http+unix://{sock.replace("/", "%2F")}',
        )  # fmt: skip
        try:
            wait_for(lambda: port_open(http) and port_open(https) and os.path.exists(sock), 'server')

            async def requests() -> list[str]:
                async with UserAgent() as ua:
                    plain = await (await ua.get(f'http://127.0.0.1:{http}/')).text()
                async with UserAgent(ca=str(CERT_DIR / 'ca.crt')) as ua:
                    tls = await (await ua.get(f'https://localhost:{https}/')).text()
                async with UserAgent(uds=sock) as ua:
                    unix = await (await ua.get('http://localhost/')).text()
                return [plain, tls, unix]

            assert asyncio.run(requests()) == ['Hello http 127.0.0.1', 'Hello https 127.0.0.1', 'Hello http None']
        finally:
            code, err = stop(process)
        assert code == 0, err
        assert f'Web application available at http://127.0.0.1:{http}/' in err
        assert f'Web application available at https://127.0.0.1:{https}/' in err
        assert not os.path.exists(sock)

    def test_secure_cookies(self, tmp_path: Path):
        http, https = free_port(), free_port()
        extra = """
@app.get('/set/:value')
async def set_cookie(ctx):
    secure = ctx.req.query.get('secure') == '1'
    ctx.res.set_cookie(ctx.req.query['name'], ctx.stash['value'], path=ctx.req.query.get('path', '/'), secure=secure)
    await ctx.render(text='ok')

@app.get('/get/cookies')
async def get_cookies(ctx):
    await ctx.render(json=dict(ctx.req.cookies))
"""
        process = start(
            tmp_path, '-l', f'http://127.0.0.1:{http}',
            '-l', f'https://127.0.0.1:{https}?cert={CERT_DIR / "server.crt"}&key={CERT_DIR / "server.key"}',
            extra=extra,
        )  # fmt: skip
        try:
            wait_for(lambda: port_open(http) and port_open(https), 'server')

            async def requests() -> dict[str, str]:
                async with UserAgent(ca=str(CERT_DIR / 'ca.crt')) as ua:
                    secure, insecure = f'https://127.0.0.1:{https}', f'http://127.0.0.1:{http}'
                    await ua.get(f'{secure}/set/1?name=a&secure=1')
                    await ua.get(f'{secure}/set/1?name=b')
                    # Secure cookies can only be set and replaced with HTTPS
                    await ua.get(f'{insecure}/set/2?name=a')
                    await ua.get(f'{insecure}/set/2?name=a&path=/get')
                    await ua.get(f'{insecure}/set/2?name=b')
                    await ua.get(f'{insecure}/set/2?name=c&secure=1')
                    return await (await ua.get(f'{secure}/get/cookies')).json()

            assert asyncio.run(requests()) == {'a': '1', 'b': '2'}
        finally:
            stop(process)

    def test_client_debug_tls_and_unix_socket(self, tmp_path: Path, socket_dir: str, monkeypatch, capsys):
        monkeypatch.setenv('MOJO_CLIENT_DEBUG', '1')
        https = free_port()
        sock = os.path.join(socket_dir, 'app.sock')
        process = start(
            tmp_path,
            '-l', f'https://127.0.0.1:{https}?cert={CERT_DIR / "server.crt"}&key={CERT_DIR / "server.key"}',
            '-l', f'http+unix://{sock.replace("/", "%2F")}',
        )  # fmt: skip
        try:
            wait_for(lambda: port_open(https) and os.path.exists(sock), 'server')

            async def requests() -> None:
                async with UserAgent(ca=str(CERT_DIR / 'ca.crt')) as ua:
                    await ua.get(f'https://localhost:{https}/')
                async with UserAgent(uds=sock) as ua:
                    await ua.get('http://localhost/')

            asyncio.run(requests())
        finally:
            stop(process)

        # TLS connections are shown decrypted
        err = capsys.readouterr().err
        assert f'-- Client >>> Server (localhost:{https})\nGET / HTTP/1.1\\x0d\n' in err
        assert f'-- Client <<< Server (localhost:{https})\nHTTP/1.1 200 OK\\x0d\n' in err
        assert f'-- Client >>> Server ({sock})\nGET / HTTP/1.1\\x0d\n' in err
        assert f'-- Client <<< Server ({sock})\nHTTP/1.1 200 OK\\x0d\n' in err

    def test_client_certificates(self, tmp_path: Path):
        port = free_port()
        tls = f'cert={CERT_DIR / "server.crt"}&key={CERT_DIR / "server.key"}&ca={CERT_DIR / "ca.crt"}&verify=1'
        process = start(tmp_path, '-l', f'https://127.0.0.1:{port}?{tls}')
        try:
            wait_for(lambda: port_open(port), 'server')

            async def request(**options: Any) -> str:
                async with UserAgent(ca=str(CERT_DIR / 'ca.crt'), **options) as ua:
                    return await (await ua.get(f'https://localhost:{port}/')).text()

            cert = {'cert': str(CERT_DIR / 'client.crt'), 'key': str(CERT_DIR / 'client.key')}
            assert asyncio.run(request(**cert)) == 'Hello https 127.0.0.1'
            with pytest.raises(UserAgentError):
                asyncio.run(request())
        finally:
            stop(process)

    def test_development_certificate(self, tmp_path: Path):
        port = free_port()
        process = start(tmp_path, '-l', f'https://127.0.0.1:{port}')
        try:
            wait_for(lambda: port_open(port), 'server')

            async def request() -> str:
                async with UserAgent(insecure=True) as ua:
                    return await (await ua.get(f'https://127.0.0.1:{port}/')).text()

            assert asyncio.run(request()) == 'Hello https 127.0.0.1'
        finally:
            stop(process)

    def test_workers(self, tmp_path: Path):
        port = free_port()
        # Workers import the application again, the log level has to reach them too
        extra = "@app.get('/level')\nasync def level(ctx):\n    await ctx.render(text=str(ctx.app.log.level))\n"
        process = start(tmp_path, '-l', f'http://127.0.0.1:{port}', '--workers', '2', '-L', 'info', extra=extra)
        try:
            wait_for(lambda: port_open(port), 'server')

            async def request() -> str:
                async with UserAgent() as ua:
                    return await (await ua.get(f'http://127.0.0.1:{port}/')).text()

            assert asyncio.run(request()) == 'Hello http 127.0.0.1'

            async def level() -> str:
                async with UserAgent() as ua:
                    return await (await ua.get(f'http://127.0.0.1:{port}/level')).text()

            assert asyncio.run(level()) == '20'
        finally:
            code, err = stop(process)
        assert code == 0, err

    def test_workers_need_one_location(self, tmp_path: Path):
        process = start(tmp_path, '-l', 'http://127.0.0.1:1', '-l', 'http://127.0.0.1:2', '--reload')
        _, err = process.communicate(timeout=15)
        assert process.returncode == 1
        assert 'Only one location can be used with --reload or --workers' in err

    def test_root_path(self, tmp_path: Path):
        port = free_port()
        extra = "@app.get('/url')\nasync def url(ctx):\n    await ctx.render(text=ctx.url_for('index'))\n"
        process = start(tmp_path, '-l', f'http://127.0.0.1:{port}', '--root-path', '/myapp', extra=extra)
        try:
            wait_for(lambda: port_open(port), 'server')

            async def request() -> str:
                async with UserAgent() as ua:
                    return await (await ua.get(f'http://127.0.0.1:{port}/url')).text()

            assert asyncio.run(request()) == '/myapp/'
        finally:
            stop(process)

    @pytest.mark.parametrize(('args', 'expected'), [((), 'Hello http 127.0.0.1'), (('-p',), 'Hello https 1.2.3.4')])
    def test_proxy(self, tmp_path: Path, args: tuple[str, ...], expected: str):
        port = free_port()
        process = start(tmp_path, '-l', f'http://127.0.0.1:{port}', *args)
        try:
            wait_for(lambda: port_open(port), 'server')

            async def request() -> str:
                headers = {'X-Forwarded-For': '6.6.6.6, 1.2.3.4', 'X-Forwarded-Proto': 'https'}
                async with UserAgent() as ua:
                    return await (await ua.get(f'http://127.0.0.1:{port}/', headers=headers)).text()

            assert asyncio.run(request()) == expected
        finally:
            stop(process)

    def test_server_debug(self, tmp_path: Path, monkeypatch):
        monkeypatch.setenv('MOJO_SERVER_DEBUG', '1')
        port = free_port()
        process = start(tmp_path, '-l', f'http://127.0.0.1:{port}')
        try:
            wait_for(lambda: port_open(port), 'server')

            async def request() -> str:
                async with UserAgent() as ua:
                    return await (await ua.get(f'http://127.0.0.1:{port}/')).text()

            assert asyncio.run(request()) == 'Hello http 127.0.0.1'
        finally:
            _, err = stop(process)
        assert '-- Server <<< Client (127.0.0.1:' in err
        assert 'GET / HTTP/1.1\\x0d' in err
        assert '-- Server >>> Client (127.0.0.1:' in err

    def test_requests_need_workers(self, tmp_path: Path):
        process = start(tmp_path, '-l', f'http://127.0.0.1:{free_port()}', '--requests', '100')
        _, err = process.communicate(timeout=15)
        assert process.returncode == 1
        assert '--requests can only be used with --workers' in err

    def test_startup_error(self, tmp_path: Path):
        extra = "@app.on_start\nasync def fail(app):\n    raise RuntimeError('Database is down')\n"
        process = start(tmp_path, '-l', f'http://127.0.0.1:{free_port()}', extra=extra)
        _, err = process.communicate(timeout=15)
        assert process.returncode == 1
        assert 'Database is down' in err

    def test_invalid_listen(self, tmp_path: Path):
        process = start(tmp_path, '-l', 'ftp://*:21')
        _, err = process.communicate(timeout=15)
        assert process.returncode == 1
        assert 'Unsupported listen location' in err
