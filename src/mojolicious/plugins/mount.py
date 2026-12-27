"""Mount ASGI applications."""

import re
from collections.abc import MutableMapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from mojolicious.asgi import ASGIApp, Lifespan, relative_path

if TYPE_CHECKING:
    from mojolicious.app import App


@dataclass(slots=True)
class Mount:
    """ASGI application mounted under a path prefix and optionally a host."""

    prefix: str
    app: ASGIApp
    host: re.Pattern[str] | None = None
    lifespan: Lifespan | None = None

    def matches(self, scope: MutableMapping[str, Any]) -> bool:
        """Check if a connection should be handled by the mounted application."""
        path = relative_path(scope)
        if self.prefix and path != self.prefix and not path.startswith(self.prefix + '/'):
            return False
        if self.host is None:
            return True
        host = next((value for name, value in scope['headers'] if name == b'host'), b'').decode('latin-1')
        return self.host.search(host) is not None

    def scope(self, scope: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
        """Build the scope for the mounted application.

        The prefix is added to the root path (the path always includes the root path in ASGI).
        """
        mounted = {**scope, 'root_path': scope.get('root_path', '') + self.prefix}
        # Like ASGI servers, every request gets a copy of the state from the lifespan startup
        if self.lifespan is not None and self.lifespan.state:
            mounted['state'] = {**scope.get('state', {}), **self.lifespan.state}
        return mounted


def mount(parent: 'App', /, *, app: ASGIApp, path: str = '/', host: str | None = None) -> Mount:
    r"""Mount any ASGI application under a path prefix, including other Mojolicious applications.

    Mounted applications are started and stopped together with the parent, other ASGI applications with lifespan
    events. Mounted Mojolicious applications also use the `mode`, log level, `secrets` and `max_request_size` of the
    parent.

    >>> app.plugin(mount, app=blog, path='/blog')
    >>> app.plugin(mount, app=fastapi_app, path='/api', host=r'^api\.example\.com$')
    """
    from mojolicious.app import App

    # The same application can be mounted more than once, but must only be started once
    previous = next((entry for entry in parent.mounts if entry.app is app), None)
    entry = Mount(path.rstrip('/'), app, re.compile(host) if host is not None else None)
    parent.mounts.append(entry)
    if previous is not None:
        entry.lifespan = previous.lifespan
        return entry

    if isinstance(app, App):

        def share() -> None:
            app.secrets = parent.secrets
            app.max_request_size = parent.max_request_size
            app.mode = parent.mode
            app.log.setLevel(parent.log.level)

        share()

        async def start(_: 'App') -> None:
            # Again, because the parent might have changed them after mounting
            share()
            app.warmup()
            await app.hooks.server_start(app)

        async def stop(_: 'App') -> None:
            await app.hooks.server_stop(app)

        parent.hooks.add_hook('app:start', start)
        parent.hooks.add_hook('app:stop', stop)
    else:
        lifespan = entry.lifespan = Lifespan(app, parent.log)

        async def start_lifespan(_: 'App') -> None:
            await lifespan.start()

        async def stop_lifespan(_: 'App') -> None:
            await lifespan.stop()

        parent.hooks.add_hook('app:start', start_lifespan)
        parent.hooks.add_hook('app:stop', stop_lifespan)

    return entry
