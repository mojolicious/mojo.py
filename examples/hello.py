"""Hello World with HTML, JSON, WebSockets and Server-Sent Events, run with "python examples/hello.py server"."""

import asyncio

from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(inline=TEMPLATE, title='Hello')


@app.get('/hello/:name').to(name='World')
async def hello(ctx):
    await ctx.respond_to(json={'json': {'hello': ctx.stash['name']}}, any={'text': f'Hello {ctx.stash["name"]}!'})


@app.websocket('/echo')
async def echo(ctx):
    ws = await ctx.accept()
    async for message in ws:
        await ws.send(f'echo: {message}')


@app.get('/events')
async def events(ctx):
    for number in range(5):
        await ctx.write_sse(f'Event {number}')
        await asyncio.sleep(1)
    ctx.finish_sse()


TEMPLATE = """<!DOCTYPE html>
<html>
  <head><title>{{ title }}</title>{{ tags.favicon() }}</head>
  <body>
    <h1>{{ tags.link_to('hello', 'Say hello', values={'name': 'Mojolicious'}) }}</h1>
    <script>
      function addMessage(message) {
        const p = document.createElement('p');
        p.textContent = message;
        document.body.append(p);
      }
      const ws = new WebSocket('{{ url_for('echo') }}');
      ws.onmessage = event => addMessage(event.data);
      ws.onopen = () => ws.send('I ♥ Mojo!');
      new EventSource('{{ url_for('events') }}').onmessage = event => addMessage(event.data);
    </script>
  </body>
</html>
"""

app.start()
