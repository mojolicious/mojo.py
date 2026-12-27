"""Route patterns with placeholders that compile to regular expressions."""

import re
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

from mojolicious.util import escape_path

type PlaceholderType = str | re.Pattern[str] | list[str]


_STANDARD = r'\(\?P<p\d+>\[\^/\.\]\+\)'
_STANDARD_RE = re.compile(rf'^{_STANDARD}(\??)')
# Successive standard placeholders
_SUCCESSIVE = rf'(?:{_STANDARD}\??(?:[^\\/()\[?]|\\[^.])*){{2,}}'


class _Op(Enum):
    PLACEHOLDER = auto()
    RELAXED = auto()
    SLASH = auto()
    TEXT = auto()
    WILDCARD = auto()


@dataclass(slots=True)
class _Token:
    op: _Op
    value: str = ''
    type: str | None = None


@dataclass(slots=True)
class Match:
    """Result of a partial pattern match."""

    captures: dict[str, Any]
    remainder: str


@dataclass
class Pattern:
    """Route pattern, like `/user/:id` or `/files/*path`.

    >>> Pattern('/user/:id').match('/user/23', is_endpoint=True)
    {'id': '23'}
    """

    unparsed: str = ''
    """Normalized version of the pattern that has been parsed.

    >>> Pattern('user//:id/').unparsed
    '/user/:id'
    """

    constraints: dict[str, PlaceholderType] = field(default_factory=dict[str, PlaceholderType])
    """Regular expressions or alternatives for placeholders.

    >>> Pattern('/user/:id', constraints={'id': r'[0-9]+'}).match('/user/sri', is_endpoint=True) is None
    True
    """

    defaults: dict[str, Any] = field(default_factory=dict[str, Any])
    """Default values, placeholders that have one are optional.

    >>> Pattern('/user/:id', defaults={'id': 23}).match('/user', is_endpoint=True)
    {'id': 23}
    """

    types: dict[str, PlaceholderType] = field(default_factory=dict[str, PlaceholderType])
    """Placeholder types.

    >>> Pattern('/user/<id:num>', types={'num': r'[0-9]+'}).match('/user/23', is_endpoint=True)
    {'id': '23'}
    """

    placeholders: list[str] = field(default_factory=list[str], init=False)
    """Names of all placeholders.

    >>> Pattern('/:controller/:action').placeholders
    ['controller', 'action']
    """

    _ast: list[_Token] = field(default_factory=list[_Token], init=False, repr=False)
    # Named groups, so capture groups in constraints and types cannot shift the values of other placeholders
    _groups: dict[str, str] = field(default_factory=dict[str, str], init=False, repr=False)
    # Regular expression before optimization
    _source: str = field(default='', init=False, repr=False)
    regex: re.Pattern[str] | None = field(default=None, init=False, repr=False)
    """Compiled regular expression, `None` until the pattern has been used for the first time."""

    def __post_init__(self) -> None:
        self.parse(self.unparsed)

    def describe(self, *, is_endpoint: bool) -> str:
        """Get the regular expression the pattern compiles to, without the names of the internal groups, for humans.

        >>> Pattern('/user/:id').describe(is_endpoint=True)
        '/user/([^/.]+)'
        """
        if self.regex is None:
            self.regex = self._compile(is_endpoint)
        return re.sub(r'\(\?P<(?:p\d+|ext)>', '(', self._source)

    def match(self, path: str, *, is_endpoint: bool) -> dict[str, Any] | None:
        """Match the whole path and return the captured placeholder values, or `None` if it does not match.

        >>> Pattern('/test/:name').match('/test/sebastian', is_endpoint=True)
        {'name': 'sebastian'}
        >>> Pattern('/test/:name').match('/foo', is_endpoint=True) is None
        True
        """
        result = self.match_partial(path, is_endpoint=is_endpoint)
        if result is None or result.remainder not in ('', '/'):
            return None
        return result.captures

    def match_partial(self, path: str, *, is_endpoint: bool) -> Match | None:
        """Match the start of a path and return the captured placeholder values together with the remainder.

        >>> match = Pattern('/user/:id').match_partial('/user/23/edit', is_endpoint=False)
        >>> match.captures, match.remainder
        ({'id': '23'}, '/edit')
        """
        if self.regex is None:
            self.regex = self._compile(is_endpoint)
        if (match := self.regex.match(path)) is None:
            return None

        captures = dict(self.defaults)
        for group, value in match.groupdict().items():
            if value is not None:
                captures[self._groups[group]] = value
        return Match(captures, path[match.end() :])

    def parse(self, path: str) -> 'Pattern':
        """Parse a pattern.

        >>> Pattern().parse('/user/:id').placeholders
        ['id']
        """
        self.unparsed = re.sub(r'/$', '', re.sub(r'^/*|/+', '/', path))
        self.placeholders = []
        self._ast = []
        self.regex = None
        self._tokenize()
        return self

    def render(self, values: dict[str, Any], *, is_endpoint: bool) -> str:
        """Render the pattern into an escaped path with placeholder values.

        Only wildcard placeholders can contain slashes.

        >>> Pattern('/user/:id').render({'id': 24}, is_endpoint=True)
        '/user/24'
        >>> Pattern('/test/:id').render({'id': 'a/b'}, is_endpoint=True)
        '/test/a%2Fb'
        """
        optional = values.get('ext') is None
        parts: list[str] = []
        for token in self._ast:
            if token.op is _Op.SLASH:
                if not optional:
                    parts.insert(0, '/')
            elif token.op is _Op.TEXT:
                parts.insert(0, escape_path(token.value))
                optional = False
            else:
                has_default = token.value in self.defaults
                default = self.defaults.get(token.value)
                value = values.get(token.value, default)
                if not has_default or default != value:
                    optional = False
                if not optional:
                    text = '' if value is None else str(value)
                    parts.insert(0, escape_path(text, slash=token.op is _Op.WILDCARD))

        path = ''.join(parts)
        return f'{path}.{escape_path(str(values["ext"]))}' if is_endpoint and values.get('ext') is not None else path

    def _compile(self, with_extension: bool) -> re.Pattern[str]:
        parts: list[str] = []
        block = ''
        optional = True
        self._groups = {}

        for token in self._ast:
            if token.op is _Op.SLASH:
                parts.insert(0, f'(?:/{block})?' if optional else f'/{block}')
                block = ''
                optional = True
                continue

            if token.op is _Op.TEXT:
                part = re.escape(token.value)
                optional = False
            else:
                if token.type is not None:
                    part = self._compile_type(self.types.get(token.type, '(?!)'))
                elif self.constraints.get(token.value) is not None:
                    part = self._compile_type(self.constraints[token.value])
                elif token.op is _Op.WILDCARD:
                    part = '.*'
                elif token.op is _Op.RELAXED:
                    part = '[^/]+'
                else:
                    part = '[^/.]+'
                group = f'p{len(self._groups)}'
                self._groups[group] = token.value
                part = f'(?P<{group}>{part})'

                if token.value in self.defaults:
                    part += '?'
                else:
                    optional = False

            block = part + block

        extension = ''
        if with_extension and (ext := self.constraints.get('ext')) is not None:
            self._groups['ext'] = 'ext'
            regex = rf'\.(?P<ext>{self._compile_type(ext)})'
            extension = f'/?(?:{regex})?$' if 'ext' in self.defaults else f'/?{regex}$'

        source = ''.join(parts)
        self._source = source + extension
        return re.compile(self._optimize(source, extension) + extension, re.DOTALL)

    @staticmethod
    def _compile_type(value: PlaceholderType) -> str:
        # Always used inside a named group, so alternatives need no group of their own
        if isinstance(value, re.Pattern):
            return value.pattern
        if isinstance(value, str):
            return value
        return '|'.join(re.escape(alternative) for alternative in sorted(value, reverse=True))

    def _optimize(self, source: str, extension: str) -> str:
        # Successive placeholders end at a slash, a dot, or the end of the pattern, but there can be placeholders of
        # another kind in between
        types = [*self.types.values(), *self.constraints.values()]
        others = '|'.join(re.escape(regex) for regex in ['[^/]+', '.*', *map(self._compile_type, types)])
        rest = rf'\(\?P<p\d+>(?:{others})\)(?:{_STANDARD}|\(\?P<p\d+>(?:{others})\)|[^\\/()\[]|\\.)*'

        def replace(match: re.Match[str]) -> str:
            successive, other, end = match.groups()
            if not other:
                return _compile_successive(successive)
            if end != '/':
                is_last = source[match.end() + len(other) :] in ('', ')?')
                end = extension if extension and is_last else '(?![^/.])'
            # Lookaheads must not capture anything
            following = re.sub(r'\(\?P<(?:p\d+|ext)>', '(?:', other + end)
            return _compile_successive(successive, f'(?={following})')

        return re.sub(rf'({_SUCCESSIVE})(?=({rest})?(/|\\\.|\)|$))', replace, source)

    def _tokenize(self) -> None:
        in_name = False
        ast = self._ast

        for char in self.unparsed:
            if char == '<':
                ast.append(_Token(_Op.PLACEHOLDER))
                in_name = True
            elif char == '>':
                in_name = False
            elif not in_name and char == ':':
                ast.append(_Token(_Op.PLACEHOLDER))
                in_name = True
            elif not in_name and char in '#*':
                ast.append(_Token(_Op.RELAXED if char == '#' else _Op.WILDCARD))
                in_name = True
            elif char == '/':
                ast.append(_Token(_Op.SLASH))
                in_name = False
            elif in_name or ast[-1].op is _Op.TEXT:
                ast[-1].value += char
            else:
                ast.append(_Token(_Op.TEXT, char))

        for token in ast:
            if token.op in (_Op.SLASH, _Op.TEXT):
                continue
            if token.value.startswith('#'):
                token.op = _Op.RELAXED
            elif token.value.startswith('*'):
                token.op = _Op.WILDCARD
            name, _, type_name = token.value.lstrip(':#*').partition(':')
            token.value = name
            token.type = type_name or None
            self.placeholders.append(name)

        ast.reverse()


def _compile_successive(successive: str, following: str = '') -> str:
    # Successive standard placeholders can only end in one place, so backtracking would be a waste of time, and the end
    # of a placeholder is only searched for if everything after it can still match (like in Perl)
    # shortcut: still quadratic, up to 0.5s for a path with 8000 characters, limit the path length if that ever matters
    parts = re.split(r'(?=\(\?P<)', successive)[1:]
    parts[-1] += following
    regex = rest = ''
    for num, part in enumerate(reversed(parts)):
        regex = part + (f'(?={rest})' if num > 1 else '') + regex
        lazy = _STANDARD_RE.sub(lambda standard: '[^/.]*?' if standard.group(1) else '[^/.]+?', part)
        rest = f'(?>{lazy}){rest}'
    # Most hostile paths cannot match at all
    return f'(?={rest})(?>{regex})'
