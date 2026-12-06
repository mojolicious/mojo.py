"""Naive in-memory cache."""

from collections.abc import Hashable


class Cache[T]:
    """Cache with a maximum size, the oldest entries are removed first."""

    def __init__(self, max_size: int = 100) -> None:
        self.max_size = max_size
        self._entries: dict[Hashable, T] = {}

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: Hashable) -> T | None:
        """Get a cached value."""
        return self._entries.get(key)

    def set(self, key: Hashable, value: T) -> None:
        """Cache a value."""
        if self.max_size <= 0:
            return
        # Replacing a value does not make the cache any larger
        while key not in self._entries and len(self._entries) >= self.max_size:
            del self._entries[next(iter(self._entries))]
        self._entries[key] = value
