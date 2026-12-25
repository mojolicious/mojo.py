"""HTTP headers."""

import re
from collections.abc import Iterable, Iterator

from mojolicious.util import header_params

HOP_BY_HOP = frozenset(
    ['connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailer', 'transfer-encoding',
     'upgrade']
)  # fmt: skip

_LINK_RE = re.compile(r'^[,\s]*<(.+?)>(.+)$', re.DOTALL)


class Headers:
    """Case-insensitive collection of HTTP headers that preserves the original case of names.

    >>> headers = Headers([('Content-Type', 'text/plain')])
    >>> headers['content-type']
    'text/plain'
    >>> headers['X-Test'] = 'works'
    >>> del headers['X-Test']
    """

    def __init__(self, pairs: Iterable[tuple[str, str]] = ()) -> None:
        self._headers: dict[str, tuple[str, list[str]]] = {}
        for name, value in pairs:
            key = name.lower()
            if key in self._headers:
                self._headers[key][1].append(value)
            else:
                self._headers[key] = (name, [value])

    def __contains__(self, name: str) -> bool:
        return name.lower() in self._headers

    def __delitem__(self, name: str) -> None:
        if name not in self:
            raise KeyError(name)
        self.remove(name)

    def __getitem__(self, name: str) -> str:
        if (value := self.get(name)) is None:
            raise KeyError(name)
        return value

    def __iter__(self) -> Iterator[tuple[str, str]]:
        for name, values in self._headers.values():
            for value in values:
                yield name, value

    def __setitem__(self, name: str, value: str) -> None:
        self.set(name, value)

    def __str__(self) -> str:
        return ''.join(f'{name}: {value}\r\n' for name, value in self) + '\r\n'

    def append(self, name: str, value: str) -> 'Headers':
        """Append a value to a header. Values are joined with commas, except for `Set-Cookie`."""
        _check_line_breaks(name, value)
        key = name.lower()
        if key not in self._headers:
            return self.set(name, value)
        values = self._headers[key][1]
        if key == 'set-cookie':
            values.append(value)
        else:
            values[:] = [', '.join([*values, value])]
        return self

    def copy(self) -> 'Headers':
        """Create a copy of the headers."""
        return Headers(self)

    def dehop(self) -> 'Headers':
        """Remove hop-by-hop headers that should not be retransmitted by proxies."""
        for name in HOP_BY_HOP:
            self._headers.pop(name, None)
        return self

    def get(self, name: str) -> str | None:
        """Get the value of a header, multiple values are joined with commas."""
        header = self._headers.get(name.lower())
        return None if header is None else ', '.join(header[1])

    def get_all(self, name: str) -> list[str]:
        """Get all values of a header."""
        header = self._headers.get(name.lower())
        return [] if header is None else list(header[1])

    def get_links(self) -> dict[str, dict[str, str]]:
        """Parse the `Link` header (RFC 5988) into a dictionary keyed by `rel`."""
        links: dict[str, dict[str, str]] = {}
        value = self.get('Link') or ''
        while value and (match := _LINK_RE.match(value)) is not None:
            params, value = header_params(match.group(2))
            if 'rel' in params and params['rel'] not in links:
                links[params['rel']] = {**params, 'link': match.group(1)}
        return links

    def remove(self, name: str) -> 'Headers':
        """Remove a header."""
        self._headers.pop(name.lower(), None)
        return self

    def set(self, name: str, value: str) -> 'Headers':
        """Replace all values of a header, line breaks raise `ValueError`."""
        _check_line_breaks(name, value)
        self._headers[name.lower()] = (name, [value])
        return self

    def set_links(self, links: dict[str, str]) -> 'Headers':
        """Generate a `Link` header from a dictionary keyed by `rel`."""
        return self.set('Link', ', '.join(f'<{link}>; rel="{rel}"' for rel, link in links.items()))

    def to_dict(self) -> dict[str, str]:
        """Convert headers into a dictionary, multiple values are joined with commas."""
        return {name: ', '.join(values) for name, values in self._headers.values()}


def _check_line_breaks(name: str, value: str) -> None:
    # Line breaks would inject more headers
    if any(char in part for part in (name, value) for char in '\r\n'):
        raise ValueError(f'Invalid characters in {name!r} header')
