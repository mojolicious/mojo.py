"""Hello World benchmark, start the server and use any HTTP benchmarking tool, like oha or wrk.

    $ MOJO_MODE=production MOJO_LOG_LEVEL=error python benchmarks/hello.py server -l http://127.0.0.1:3000 -w 4
    $ oha -z 10s -c 100 http://127.0.0.1:3000/
"""

from mojolicious import App

app = App()


@app.get('/')
async def index(ctx):
    await ctx.render(text='Hello World!')


app.start()
