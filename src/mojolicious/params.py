"""Form and query parameters."""

from collections.abc import Iterable, Iterator, Mapping
from typing import cast
from urllib.parse import parse_qsl, urlencode


class Params:
    """Ordered multi-value container for query and form parameters.

    >>> params = Params('foo=bar&foo=baz')
    >>> params.get('foo'), params.get_all('foo')
    ('bar', ['bar', 'baz'])
    """

    def __init__(self, init: str | Iterable[tuple[str, str]] | Mapping[str, str] | None = None) -> None:
        self._pairs: list[tuple[str, str]]
        if init is None:
            self._pairs = []
        elif isinstance(init, str):
            self._pairs = parse_qsl(init, keep_blank_values=True)
        elif isinstance(init, Mapping):
            self._pairs = list(cast(Mapping[str, str], init).items())
        else:
            self._pairs = list(init)

    def __bool__(self) -> bool:
        return bool(self._pairs)

    def __contains__(self, name: str) -> bool:
        return any(key == name for key, _ in self._pairs)

    def __iter__(self) -> Iterator[tuple[str, str]]:
        return iter(list(self._pairs))

    def __len__(self) -> int:
        return len(self._pairs)

    def __repr__(self) -> str:
        return f'Params({self._pairs!r})'

    def __str__(self) -> str:
        return urlencode(self._pairs)

    def append(self, name: str, value: str) -> 'Params':
        """Append a value."""
        self._pairs.append((name, value))
        return self

    def get(self, name: str, default: str | None = None) -> str | None:
        """Get the first value of a parameter."""
        return next((value for key, value in self._pairs if key == name), default)

    def get_all(self, name: str) -> list[str]:
        """Get all values of a parameter."""
        return [value for key, value in self._pairs if key == name]

    @property
    def is_empty(self) -> bool:
        """Check if there are no parameters."""
        return not self._pairs

    def names(self) -> list[str]:
        """Get the names of all parameters, without duplicates."""
        return list(dict.fromkeys(key for key, _ in self._pairs))

    def remove(self, name: str) -> 'Params':
        """Remove all values of a parameter."""
        self._pairs = [(key, value) for key, value in self._pairs if key != name]
        return self

    def remove_empty(self) -> 'Params':
        """Create a copy without empty values."""
        return Params((key, value) for key, value in self._pairs if value != '')

    def set(self, name: str, value: str) -> 'Params':
        """Replace all values of a parameter."""
        return self.remove(name).append(name, value)

    def to_dict(self) -> dict[str, str]:
        """Convert parameters into a dictionary, the last value wins for duplicate names."""
        return dict(self._pairs)
