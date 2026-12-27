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
        """Append a value to a header.

        Values are joined with commas, except for `Set-Cookie`. Line breaks raise `ValueError`.

        >>> Headers([('Vary', 'Accept')]).append('Vary', 'Accept-Encoding').get('Vary')
        'Accept, Accept-Encoding'
        """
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
        """Create a copy of the headers.

        >>> headers = Headers([('Accept', '*/*')])
        >>> headers.copy().set('Accept', 'text/html').to_dict(), headers.to_dict()
        ({'Accept': 'text/html'}, {'Accept': '*/*'})
        """
        return Headers(self)

    def dehop(self) -> 'Headers':
        """Remove hop-by-hop headers that should not be retransmitted by proxies.

        >>> Headers([('Connection', 'close'), ('Accept', '*/*')]).dehop().to_dict()
        {'Accept': '*/*'}
        """
        for name in HOP_BY_HOP:
            self._headers.pop(name, None)
        return self

    def get(self, name: str) -> str | None:
        """Get the value of a header, multiple values are joined with commas, or `None` if it does not exist.

        >>> headers = Headers([('Accept', 'text/html'), ('Accept', 'text/plain')])
        >>> headers.get('accept')
        'text/html, text/plain'
        >>> headers.get('Host') is None
        True
        """
        header = self._headers.get(name.lower())
        return None if header is None else ', '.join(header[1])

    def get_all(self, name: str) -> list[str]:
        """Get all values of a header.

        >>> Headers([('Set-Cookie', 'a=b'), ('Set-Cookie', 'c=d')]).get_all('Set-Cookie')
        ['a=b', 'c=d']
        """
        header = self._headers.get(name.lower())
        return [] if header is None else list(header[1])

    def get_links(self) -> dict[str, dict[str, str]]:
        """Parse the `Link` header (RFC 5988) into a dictionary keyed by `rel`.

        >>> headers = Headers([('Link', '<http://example.com/foo>; rel="next"; title="Foo"')])
        >>> headers.get_links()['next']
        {'rel': 'next', 'title': 'Foo', 'link': 'http://example.com/foo'}
        """
        links: dict[str, dict[str, str]] = {}
        value = self.get('Link') or ''
        while value and (match := _LINK_RE.match(value)) is not None:
            params, value = header_params(match.group(2))
            if 'rel' in params and params['rel'] not in links:
                links[params['rel']] = {**params, 'link': match.group(1)}
        return links

    def remove(self, name: str) -> 'Headers':
        """Remove a header.

        >>> Headers([('Accept', '*/*'), ('Host', 'example.com')]).remove('Accept').to_dict()
        {'Host': 'example.com'}
        """
        self._headers.pop(name.lower(), None)
        return self

    def set(self, name: str, value: str) -> 'Headers':
        """Replace all values of a header, line breaks raise `ValueError`.

        >>> Headers([('Vary', 'Accept')]).set('Vary', '*').get('Vary')
        '*'
        """
        _check_line_breaks(name, value)
        self._headers[name.lower()] = (name, [value])
        return self

    def set_links(self, links: dict[str, str]) -> 'Headers':
        """Generate a `Link` header from a dictionary keyed by `rel`.

        >>> Headers().set_links({'next': 'http://example.com/foo', 'prev': 'http://example.com/bar'}).get('Link')
        '<http://example.com/foo>; rel="next", <http://example.com/bar>; rel="prev"'
        """
        return self.set('Link', ', '.join(f'<{link}>; rel="{rel}"' for rel, link in links.items()))

    def to_dict(self) -> dict[str, str]:
        """Convert headers into a dictionary, multiple values are joined with commas.

        >>> Headers([('Accept', 'text/html'), ('Accept', 'text/plain')]).to_dict()
        {'Accept': 'text/html, text/plain'}
        """
        return {name: ', '.join(values) for name, values in self._headers.values()}


def _check_line_breaks(name: str, value: str) -> None:
    # Line breaks would inject more headers
    if any(char in part for part in (name, value) for char in '\r\n'):
        raise ValueError(f'Invalid characters in {name!r} header')
