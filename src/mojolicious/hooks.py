"""Named async hooks to extend the framework."""

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, Literal, get_args

from mojolicious.util import maybe_await

if TYPE_CHECKING:
    from mojolicious.app import App

type Hook = Callable[..., Any]
type AppHook = Literal[
    'app:start', 'app:stop', 'app:warmup', 'command:after', 'command:before', 'command:init', 'dispatch:before',
    'render:before', 'router:before', 'send:before', 'server:start', 'server:stop', 'static:before'
]  # fmt: skip
type UserAgentHook = Literal['request', 'websocket']

APP_HOOKS = frozenset(get_args(AppHook.__value__))
USER_AGENT_HOOKS = frozenset(get_args(UserAgentHook.__value__))


class Hooks:
    """Hook chains, each handler is awaited in order and the first result that is not `None` ends the chain."""

    def __init__(self, names: Iterable[str]) -> None:
        self._hooks: dict[str, list[Hook]] = {}
        self._names = frozenset(names)
        self._lifecycle_score = 0

    def add_hook(self, name: str, fn: Hook) -> None:
        """Add a hook handler, unknown hook names raise `ValueError`."""
        if name not in self._names:
            raise ValueError(f'Unknown hook "{name}"')
        self._hooks.setdefault(name, []).append(fn)

    def remove_hook(self, name: str, fn: Hook | None = None) -> None:
        """Remove one or all handlers of a hook."""
        if fn is None:
            self._hooks.pop(name, None)
        elif name in self._hooks:
            self._hooks[name] = [hook for hook in self._hooks[name] if hook is not fn]

    async def run_hook(self, name: str, *args: Any) -> Any:
        """Run a hook chain."""
        for fn in list(self._hooks.get(name, [])):
            result = await maybe_await(fn(*args))
            if result is not None:
                return result
        return None

    async def command_before(self, app: 'App', args: list[str]) -> Any:
        """Run the `command:before` hook and start the application."""
        result = await self.run_hook('command:before', app, args)
        await self._app_start(app)
        return result

    async def command_after(self, app: 'App', args: list[str]) -> None:
        """Run the `command:after` hook and stop the application."""
        await self.run_hook('command:after', app, args)
        await self._app_stop(app)

    async def server_start(self, app: 'App') -> None:
        """Run the `server:start` hook and start the application."""
        await self.run_hook('server:start', app)
        await self._app_start(app)

    async def server_stop(self, app: 'App') -> None:
        """Run the `server:stop` hook and stop the application."""
        await self.run_hook('server:stop', app)
        await self._app_stop(app)

    async def _app_start(self, app: 'App') -> None:
        if self._lifecycle_score == 0:
            await self.run_hook('app:start', app)
        self._lifecycle_score += 1

    async def _app_stop(self, app: 'App') -> None:
        self._lifecycle_score -= 1
        if self._lifecycle_score == 0:
            await self.run_hook('app:stop', app)
