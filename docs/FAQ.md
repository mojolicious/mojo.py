
# FAQ

## What about backwards compatibility?

Mojolicious is currently highly experimental, and until the 1.0 release APIs can still change without warning.

From 1.0 onward, we will always deprecate a feature for at least 3 months, during which it issues `DeprecationWarning`
warnings, before removing or changing it in incompatible ways between major releases. New features can however be
marked as experimental to explicitly exclude them from these rules. So, as long as you are not using anything marked
experimental, untested, or undocumented, you can always count on backwards compatibility, everything else would be
considered a bug. To completely avoid any risk of accidental breakage, we do recommend pinning versions with a lock file,
like `uv.lock`, for production setups. Mojolicious supports CPython 3.12 and newer, and support for a Python version is
only dropped after it has reached its end of life.

## Why are the dependencies hidden?

All dependencies are wrapped by Mojolicious classes, your application only ever sees Mojolicious APIs. That way a
dependency can be replaced at any time without breaking your application. The deliberate exceptions are ASGI (the
interface to the rest of the ecosystem), Jinja2 template syntax and its environment for customizations, and
`markupsafe.Markup` (always import it as `mojolicious.Markup`), which are all stable standards. Errors from dependencies
are wrapped too, as `HTTPError`, `UserAgentError`, or builtins like `ValueError` and `LookupError`, but the wording of
their messages is not part of the stable API.

| Dependency | Used for |
|---|---|
| uvicorn | `server` command and test server |
| httpx2 | User-agent |
| Jinja2, MarkupSafe | Templates |
| python-multipart | Multipart forms and file uploads |
| PyYAML | YAML support |
| jsonschema | JSON schema validation |
| cryptography (optional) | Encrypted sessions, with the `mojolicious[encrypted]` extra |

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

## Do actions need to be async?

Actions can also be normal functions, but most context methods, like `ctx.render()`, are coroutines. Unlike in some
other frameworks, normal functions are not moved to a thread pool, all actions, hooks, and helpers run in the event
loop. Mojolicious is async all the way down, so blocking code should be moved to threads with `asyncio.to_thread()`.

## Can I use Mojolicious with my favorite ASGI server?

Yes, every application is an ASGI application with support for HTTP, WebSockets, and lifespan events. It also works
with ASGI middleware, can mount other ASGI and WSGI applications, and can be mounted into other frameworks, see the
[Cookbook](Cookbook.md#asgi) for recipes.

## What does "Your secret passphrase needs to be changed" mean?

Mojolicious uses secret passphrases for security features such as signed cookies and sessions. It defaults to the
public value `Insecure`, which means anyone could forge your session cookies, so we added this log message as a reminder.
You can change the passphrase with `app.secrets`. Only the first passphrase is used to create new signatures, but all of
them are used for verification, so you can rotate passphrases without invalidating existing sessions.

```python
app = App(secrets=['new_passw0rd', 'old_passw0rd', 'very_old_passw0rd'])
```
