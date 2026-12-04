async def welcome(ctx):
    await ctx.render(greeting='Welcome!', title='Example')


async def auto(ctx):
    ctx.stash['greeting'] = 'Automatic'
    ctx.stash['title'] = 'Auto'


async def data(ctx):
    await ctx.render(view='example/data')
