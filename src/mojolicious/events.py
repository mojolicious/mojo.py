"""Minimal event emitter."""

from collections.abc import Callable
from typing import Any

from mojolicious.util import maybe_await

type Listener = Callable[..., Any]


class EventEmitter:
    """Register listeners for named events, listeners may be sync or async functions."""

    def __init__(self) -> None:
        self._listeners: dict[str, list[Listener]] = {}

    async def emit(self, name: str, *args: Any) -> None:
        """Emit an event and wait for all listeners."""
        for fn in list(self._listeners.get(name, [])):
            await maybe_await(fn(*args))

    def has_listeners(self, name: str) -> bool:
        """Check if an event has listeners."""
        return bool(self._listeners.get(name))

    def on(self, name: str, fn: Listener) -> Listener:
        """Add a listener for an event, can also be used as a decorator with `functools.partial`."""
        self._listeners.setdefault(name, []).append(fn)
        return fn
