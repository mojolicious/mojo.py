"""Plugins: configuration, mount, and proxy helpers."""

import asyncio
from pathlib import Path

import pytest

from mojolicious import App
from mojolicious.plugins import env_config, json_config, mount, toml_config, yaml_config

HOME = Path(__file__).parent / 'support' / 'full_app'


class TestConfig:
    def test_toml_with_mode(self, tmp_path: Path):
        (tmp_path / 'config.toml').write_text('name = "test"\nsecrets = ["a"]\n[db]\nhost = "localhost"\n')
        (tmp_path / 'config.testing.toml').write_text('name = "testing"\n')
        app = App(home=tmp_path, mode='testing')
        assert app.plugin(toml_config) is app.config
        assert app.config == {'name': 'testing', 'secrets': ['a'], 'db': {'host': 'localhost'}}

    def test_json_and_yaml(self, tmp_path: Path):
        (tmp_path / 'config.json').write_text('{"json": true}')
        (tmp_path / 'my.yml').write_text('yaml: true\n')
        app = App(home=tmp_path)
        app.plugin(json_config)
        app.plugin(yaml_config, file='my.yml')
        assert app.config == {'json': True, 'yaml': True}

    def test_broken_yaml(self, tmp_path: Path):
        (tmp_path / 'config.yml').write_text('a: [\n')
        with pytest.raises(ValueError):
            App(home=tmp_path).plugin(yaml_config)

    def test_mojo_config(self, tmp_path: Path, monkeypatch):
        (tmp_path / 'config.toml').write_text('name = "default"\n')
        (tmp_path / 'test.toml').write_text('name = "test"\n')
        (tmp_path / 'test.testing.toml').write_text('mode = "testing"\n')
        (tmp_path / 'explicit.toml').write_text('name = "explicit"\n')

        monkeypatch.setenv('MOJO_CONFIG', 'test.toml')
        assert App(home=tmp_path, mode='testing').plugin(toml_config) == {'name': 'test', 'mode': 'testing'}
        monkeypatch.setenv('MOJO_CONFIG', str(tmp_path / 'test.toml'))
        assert App(home=tmp_path).plugin(toml_config) == {'name': 'test'}
        assert App(home=tmp_path).plugin(toml_config, file='explicit.toml') == {'name': 'explicit'}

    def test_missing_file(self, tmp_path: Path):
        with pytest.raises(FileNotFoundError):
            App(home=tmp_path).plugin(toml_config)

    def test_env_config(self, monkeypatch):
        monkeypatch.setenv('MYAPP_SECRETS', '["a", "b"]')
        monkeypatch.setenv('MYAPP_NAME', 'Mojolicious')
        monkeypatch.setenv('MYAPP_DB__HOST', 'localhost')
        monkeypatch.setenv('MYAPP_DB__PORT', '5432')
        monkeypatch.setenv('MYAPP_', 'ignored')
        monkeypatch.setenv('OTHER_NAME', 'ignored')

        app = App(config={'db': {'user': 'sri'}, 'name': 'old'})
        assert app.plugin(env_config, prefix='MYAPP_') == {
            'db': {'user': 'sri', 'host': 'localhost', 'port': 5432},
            'name': 'Mojolicious',
            'secrets': ['a', 'b'],
        }


class TestMount:
    @pytest.fixture
    def t(self):
        blog = App()

        @blog.get('/')
        async def blog_index(ctx):
            await ctx.render(text=f'Blog at {ctx.url_for("blog_post", id=1)}')

        @blog.get('/blog-intro')
        async def blog_intro(ctx):
            await ctx.render(text=f'Intro at {ctx.req.path}')

        @blog.get('/post/:id').name('blog_post')
        async def blog_post(ctx):
            await ctx.render(text=f'Post {ctx.stash["id"]}')

        async def raw_asgi(scope, receive, send):
            body = f'{scope["root_path"]} {scope["path"]}'.encode()
            await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', b'text/plain')]})
            await send({'type': 'http.response.body', 'body': body})

        app = App()
        app.plugin(mount, app=blog, path='/blog')
        app.plugin(mount, app=raw_asgi, path='/raw')
        app.plugin(mount, app=raw_asgi, host=r'^api\.')

        @app.get('/')
        async def index(ctx):
            await ctx.render(text='Main')

        with app.test_ua() as t:
            yield t

    def test_mojo_app(self, t):
        t.get_ok('/').body_is('Main')
        t.get_ok('/blog').body_is('Blog at /blog/post/1')
        t.get_ok('/blog/post/23').body_is('Post 23')
        t.get_ok('/blogs').status_is(404)
        # The prefix must only be removed once
        t.get_ok('/blog/blog-intro').body_is('Intro at /blog-intro')

    def test_asgi_app(self, t):
        # The path always includes the root path in ASGI
        t.get_ok('/raw/foo/bar').body_is('/raw /raw/foo/bar')
        t.get_ok('/anything', headers={'Host': 'api.example.com'}).body_is(' /anything')

    def test_websockets_and_urls(self):
        chat = App()

        @chat.websocket('/ws').name('chat_ws')
        async def chat_ws(ctx):
            ws = await ctx.accept()
            await ws.send(ctx.url_for('chat_ws'))

        @chat.post('/upload')
        async def upload(ctx):
            await ctx.render(text=str(len(await ctx.req.buffer())))

        app = App()
        app.plugin(mount, app=chat, path='/chat')
        # Changed after mounting, the mounted app gets them when the server starts
        app.max_request_size = 10
        app.secrets = ['s3cret']
        app.mode = 'production'
        app.log.setLevel('ERROR')
        with app.test_ua() as t:
            assert chat.secrets == ['s3cret']
            assert chat.mode == 'production'
            assert chat.log.level == app.log.level
            t.websocket_ok('/chat/ws').message_ok().message_like(r'^ws://127\.0\.0\.1:\d+/chat/ws$').close_ok()
            t.post_ok('/chat/upload', body=b'x' * 10).body_is('10')
            t.post_ok('/chat/upload', body=b'x' * 11).status_is(413)

    def test_asgi_lifespan(self):
        events = []

        async def lifespan_asgi(scope, receive, send):
            if scope['type'] == 'lifespan':
                while True:
                    message = await receive()
                    events.append(message['type'])
                    if message['type'] == 'lifespan.startup':
                        scope['state']['db'] = 'connected'
                        await send({'type': 'lifespan.startup.complete'})
                    else:
                        await send({'type': 'lifespan.shutdown.complete'})
                        return
            events.append('request')
            body = scope['state']['db'].encode()
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            await send({'type': 'http.response.body', 'body': body})

        async def no_lifespan_asgi(scope, receive, send):
            assert scope['type'] == 'http'
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            await send({'type': 'http.response.body', 'body': b'Works'})

        app = App()
        app.plugin(mount, app=lifespan_asgi, path='/lifespan')
        app.plugin(mount, app=no_lifespan_asgi, path='/none')
        with app.test_ua() as t:
            assert events == ['lifespan.startup']
            t.get_ok('/lifespan').status_is(200).body_is('connected')
            t.get_ok('/none').status_is(200).body_is('Works')
        assert events == ['lifespan.startup', 'request', 'lifespan.shutdown']

    def test_asgi_lifespan_restart(self):
        starts = []

        async def lifespan_asgi(scope, receive, send):
            if scope['type'] == 'lifespan':
                await receive()
                starts.append(len(starts) + 1)
                scope['state']['start'] = starts[-1]
                await send({'type': 'lifespan.startup.complete'})
                await receive()
                # Replies and returns right away
                await send({'type': 'lifespan.shutdown.complete'})
                return
            body = str(scope['state']['start']).encode()
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            await send({'type': 'http.response.body', 'body': body})

        # Mounted twice, but only started once, and every test user-agent starts it again in its own event loop
        app = App()
        app.plugin(mount, app=lifespan_asgi, path='/one')
        app.plugin(mount, app=lifespan_asgi, path='/two')
        with app.test_ua() as t:
            t.get_ok('/one').status_is(200).body_is('1')
            t.get_ok('/two').status_is(200).body_is('1')
        with app.test_ua() as t:
            t.get_ok('/one').status_is(200).body_is('2')
        assert starts == [1, 2]

    def test_asgi_lifespan_failed(self):
        async def failing_asgi(scope, receive, send):
            await receive()
            await send({'type': 'lifespan.startup.failed', 'message': 'No database'})

        app = App()
        app.plugin(mount, app=failing_asgi, path='/failing')
        with pytest.raises(RuntimeError, match='No database'), app.test_ua():
            pass

        async def failing_shutdown_asgi(scope, receive, send):
            await receive()
            await send({'type': 'lifespan.startup.complete'})
            await receive()
            await send({'type': 'lifespan.shutdown.failed', 'message': 'Still busy'})

        app = App()
        app.plugin(mount, app=failing_shutdown_asgi, path='/failing')
        with pytest.raises(RuntimeError, match='Still busy'), app.test_ua():
            pass


class TestProxy:
    def test_proxy_get(self):
        backend = App()

        @backend.get('/data')
        async def data(ctx):
            await ctx.res.set('X-Backend', 'yes').status(201).type('text/plain').send('Proxied ' * 200)

        frontend = App()

        with backend.test_ua() as backend_t:

            @frontend.get('/proxy')
            async def proxy(ctx):
                await ctx.proxy_get(backend_t.url + '/data', headers={'Accept-Encoding': 'gzip'})

            with frontend.test_ua() as t:
                t.get_ok('/proxy').status_is(201).header_is('X-Backend', 'yes').body_is('Proxied ' * 200)

                # Upstream connections are released even when the response has no body, which is described by the
                # upstream headers
                for _ in range(3):
                    t.head_ok('/proxy').status_is(201).header_is('X-Backend', 'yes').body_is('')
                    t.header_is('Content-Length', str(len('Proxied ' * 200)))
                pool = frontend.ua._client._transport._pool  # pyright: ignore[reportAttributeAccessIssue]
                assert not [connection for connection in pool.connections if not connection.is_idle()]

    def test_proxy_releases_connection_after_exception(self):
        backend = App()

        @backend.get('/data')
        async def data(ctx):
            await ctx.render(text='Proxied')

        frontend = App()

        @frontend.hook('send:before')
        async def fail_once(ctx, body):
            if not ctx.stash.get('failed'):
                ctx.stash['failed'] = True
                raise RuntimeError('Hook failed')

        with backend.test_ua() as backend_t:

            @frontend.get('/proxy')
            async def proxy(ctx):
                await ctx.proxy_get(backend_t.url + '/data')

            with frontend.test_ua() as t:
                t.get_ok('/proxy').status_is(500)
                pool = frontend.ua._client._transport._pool  # pyright: ignore[reportAttributeAccessIssue]
                # The connection is released right after the response has been sent
                for _ in range(100):
                    if all(connection.is_idle() for connection in pool.connections):
                        break
                    t.run(asyncio.sleep(0.05))
                else:
                    pytest.fail('Upstream connection has not been released')

    def test_proxy_does_not_share_cookies(self):
        backend = App()

        @backend.get('/login')
        async def login(ctx):
            await ctx.res.set_cookie('sid', 'alice', path='/').send('ok')

        @backend.get('/whoami')
        async def whoami(ctx):
            await ctx.render(text=ctx.req.cookies.get('sid', 'anonymous'))

        frontend = App()

        with backend.test_ua() as backend_t:

            @frontend.get('/proxy/:target')
            async def proxy(ctx):
                await ctx.proxy_get(f'{backend_t.url}/{ctx.stash["target"]}')

            @frontend.get('/shared/:target')
            async def shared(ctx):
                await ctx.proxy_get(f'{backend_t.url}/{ctx.stash["target"]}', with_jar=True)

            with frontend.test_ua() as t:
                # The cookie still reaches the client, but it is not kept for the next user
                t.get_ok('/proxy/login').status_is(200).header_like('Set-Cookie', r'^sid=alice')
                t.ua.clear_cookies()
                t.get_ok('/shared/whoami').status_is(200).body_is('anonymous')

                # Cookies of the application are only sent if that has been requested
                t.get_ok('/shared/login').status_is(200)
                t.ua.clear_cookies()
                t.get_ok('/proxy/whoami').status_is(200).body_is('anonymous')
                t.get_ok('/shared/whoami').status_is(200).body_is('alice')
