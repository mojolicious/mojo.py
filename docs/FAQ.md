
# FAQ

## What about backwards compatibility?

mojo.py is currently highly experimental, and until the 1.0 release APIs can still change without warning.

From 1.0 onward, applications written today should keep working for a decade, just like many Mojolicious applications
have. Features will then only be removed after a deprecation period of at least 12 months, during which they issue
`DeprecationWarning` warnings, and all breaking changes are listed in the changelog. We support every CPython version
that has not reached its end of life yet.

## Why are the dependencies hidden?

All dependencies are wrapped by mojo.py classes, your application only ever sees mojo.py APIs. That way a dependency
can be replaced at any time without breaking your application. The deliberate exceptions are ASGI (the interface to
the rest of the ecosystem), Jinja2 template syntax, and `markupsafe.Markup`, which are all stable standards.

| Dependency | Used for |
|---|---|
| uvicorn | `server` command and test server |
| httpx2 | User-agent |
| Jinja2, MarkupSafe | Templates |
| python-multipart | Multipart forms and file uploads |
| PyYAML | YAML support |
| jsonschema | JSON schema validation |

## How do I get my IDE to autocomplete helpers?

Helpers are added to the context at runtime, so type checkers treat unknown attributes of the context as `Any`. For
autocompletion you can describe your helpers with a context subclass that is only used for type annotations.

```python
from mojolicious import Context


class MyContext(Context):
    def whois(self) -> str: ...


async def secret(ctx: MyContext):
    await ctx.render(text=ctx.whois())
```

## Why do actions need to be async?

Actions can also be normal functions, but most context methods, like `ctx.render()`, are coroutines. mojo.py is
async all the way down, so blocking code should be moved to threads with `asyncio.to_thread()`.

## Can I use mojo.py with my favorite ASGI server?

Yes, every application is an ASGI application with support for HTTP, WebSockets, and lifespan events.
