
# Cookbook

Recipes for common tasks.

## Deployment

### Built-in Web Server

The `server` command uses [uvicorn](https://www.uvicorn.org), which is production ready.

```
$ MOJO_MODE=production python app.py server -l http://*:8080 --workers 4
```

| Option | Description |
|---|---|
| `-l`, `--listen` | One or more locations to listen on, like `http://*:3000`, `http://[::1]:3000`, `http+unix:///tmp/app.sock`, `http://*?fd=3`, or `https://*:443?cert=app.crt&key=app.key&ca=ca.crt&verify=1` |
| `-w`, `--workers` | Number of worker processes |
| `--requests` | Maximum number of requests per worker before it gets restarted |
| `--graceful-timeout` | Timeout for graceful shutdown in seconds |
| `-r`, `--reload` | Restart when files change, for development |
| `-p`, `--proxy` | Trust `X-Forwarded-*` headers from reverse proxies |
| `-L`, `--level` | Log level |
| `--keep-alive-timeout` | Keep-alive timeout in seconds |
| `--max-websocket-size` | Maximum WebSocket message size in bytes |

### ASGI Servers

Every application is an ASGI application, so you can also use any ASGI server directly.

```
$ uvicorn app:app --workers 4
$ gunicorn -k uvicorn_worker.UvicornWorker -w 4 app:app
$ hypercorn app:app
```

gunicorn supports zero downtime restarts with the `HUP` signal.

### Systemd

```ini
[Unit]
Description=My mojo.py application
After=network.target

[Service]
Type=simple
User=sri
WorkingDirectory=/home/sri/myapp
Environment=MOJO_MODE=production
ExecStart=/home/sri/myapp/.venv/bin/python app.py server -l http://*:8080 --workers 4
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

### Nginx

```nginx
upstream myapp {
  server 127.0.0.1:8080;
}
server {
  listen 80;
  server_name localhost;
  location / {
    proxy_pass http://myapp;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
}
```

Start the server with `--proxy` so the forwarded headers are trusted.

## Application

### Basic Authentication

```python
@app.get('/secret')
async def secret(ctx):
    if ctx.req.userinfo != 'Bender:rocks':
        ctx.res.set('WWW-Authenticate', 'Basic')
        return await ctx.render(text='Authentication required!', status=401)
    await ctx.render(text='Hello Bender!')
```

### Configuration Files

```python
from mojolicious.plugins import toml_config

app.plugin(toml_config)
app.plugin(toml_config, file='myapp.toml')
```

Mode specific files like `config.production.toml` are loaded automatically, JSON and YAML are supported with the
`json_config` and `yaml_config` plugins.

Config values can also come from environment variables, which is very common for containers. Names are lowercased,
values are parsed as JSON if possible, and double underscores create nested values, so `MYAPP_DB__PORT=5432` becomes
`app.config['db']['port'] == 5432`.

```python
from mojolicious.plugins import env_config, toml_config

app.plugin(toml_config)
app.plugin(env_config, prefix='MYAPP_')
```

### Plugins

Plugins are functions that get the application, and options as keyword arguments.

```python
def alias_plugin(app, /, *, name='greet'):
    @app.helper(name)
    def greet(ctx, who):
        return f'Hello {who}!'


app.plugin(alias_plugin, name='hello')
```

Generate a plugin distribution with `mojolicious create-plugin mojolicious-plugin-myplugin`.

### Commands

Commands are modules in the `cli` directory of your application, with a `description` and a `run(app, args)` function.

```python
# cli/spy.py
description = 'Spy on application'


async def run(app, args):
    print(app.secrets)
```

They can also be added with a decorator, or registered by distributions with the `mojolicious.commands` entry point group.

```python
@app.cli.command('hello', description='Say hello')
def hello(app, args):
    print('Hello World!')
```

### Running Code Against Your Application

```
$ python app.py eval -v 'app.home'
$ python app.py eval -v 'await app.ua.get("https://mojolicious.org")'
$ python app.py repl
```

### Blocking Code

Actions run in an event loop, blocking calls like database queries with synchronous drivers stall all other requests.
Use async libraries, or move blocking code to a thread.

```python
@app.get('/report')
async def report(ctx):
    data = await asyncio.to_thread(generate_report)
    await ctx.render(json=data)
```

### Logging

The application log is a standard `logging.Logger`, and `ctx.log` adds the request id to every message.

```python
@app.get('/')
async def index(ctx):
    ctx.log.info('Something happened')
    await ctx.render(text='Hello!')
```

The level defaults to `trace` in development mode and `info` otherwise, use the `MOJO_LOG_LEVEL` environment variable
to change it. If you configure `logging` yourself, mojo.py will use your configuration.

## More

Take a look at the [FAQ](FAQ.md) too.
