from os.path import basename  # noqa: F401 (imported functions are not actions)


async def _private(ctx):
    await ctx.render(text='Private')


async def welcome(ctx):
    await ctx.render(greeting='Welcome!', title='Example')


async def auto(ctx):
    ctx.stash['greeting'] = 'Automatic'
    ctx.stash['title'] = 'Auto'


async def data(ctx):
    await ctx.render(view='example/data')
