"""Various HTTP response variants for debugging, run with "python examples/responses.py server"."""

from mojolicious import App

app = App()


async def chunks():
    yield b'Hello '
    yield b'World!'


@app.get('/res1')
async def res1(ctx):
    await ctx.render(text='Hello World!')


@app.get('/res2')
async def res2(ctx):
    await ctx.res.length(12).send(chunks())


# Chunked transfer encoding
@app.get('/res3')
async def res3(ctx):
    await ctx.res.send(chunks())


@app.get('/res4')
async def res4(ctx):
    await ctx.render(text='', status=204)


@app.get('/res5')
async def res5(ctx):
    raise Exception('Hello World!')


@app.get('/res6')
async def res6(ctx):
    await ctx.render(inline='a\n{{ 1 / 0 }}\nb\n')


@app.get('/res7')
async def res7(ctx):
    await ctx.write_sse('hello')
    await ctx.write_sse('world')
    ctx.finish_sse()


app.start()
