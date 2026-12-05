"""CSS selector engine."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from mojolicious.dom.nodes import CommentNode, ElementNode, Node, ParentNode, PINode, TextNode

_ESCAPE = r'\\[^0-9a-fA-F]|\\[0-9a-fA-F]{1,6}'
_SEPARATOR_RE = re.compile(r'\s*,\s*')
_COMBINATOR_RE = re.compile(r'\s*([>+~])\s*')
_DESCENDANT_RE = re.compile(r'\s+')
_PC_RE = re.compile(r':([\w\-]+)(?:\(((?:\([^)]+\)|[^)])+)\))?')
_TAG_RE = re.compile(rf'((?:{_ESCAPE}\s|\\[\s\S]|[^,.#:\[\s>~+])+)')
_CLASS_ID_RE = re.compile(rf'([.#])((?:{_ESCAPE}\s?|[^,.#:\[\s>~+])+)')
_ATTR_RE = re.compile(
    rf"""\[((?:{_ESCAPE}|[\w\-])+)(?:(\W)?=(?:"((?:\\"|[^"])*)"|'((?:\\'|[^'])*)'|([^\]]+?))(?:\s+(?:(i|I)|s|S))?)?\]"""
)

_NTH = frozenset(['nth-child', 'nth-last-child', 'nth-of-type', 'nth-last-of-type'])
_PLAIN = frozenset(['any-link', 'checked', 'empty', 'link', 'only-child', 'only-of-type', 'root', 'scope', 'visited'])
_SHORTCUTS = {
    'first-child': 'nth-child',
    'first-of-type': 'nth-of-type',
    'last-child': 'nth-last-child',
    'last-of-type': 'nth-last-of-type',
}


@dataclass(slots=True)
class _Attr:
    name: str
    value: re.Pattern[str] | None


@dataclass(slots=True)
class _Tag:
    name: re.Pattern[str] | None
    namespace: str | None


@dataclass(slots=True)
class _PseudoClass:
    name: str
    selectors: list[list['_Part']] = field(default_factory=list[list['_Part']])
    equation: tuple[int, int] = (0, 0)
    regex: re.Pattern[str] | None = None


type _Simple = _Attr | _Tag | _PseudoClass


@dataclass(slots=True)
class _Compound:
    simples: list[_Simple] = field(default_factory=list[_Simple])


@dataclass(slots=True)
class _Combinator:
    value: Literal[' ', '>', '+', '~']


type _Part = _Compound | _Combinator
type _Complex = list[_Part]
type _SelectorList = list[_Complex]


class Selector:
    """Compiled CSS selector.

    >>> Selector('div > p.intro').first(tree)
    """

    def __init__(self, selector: str, namespaces: dict[str, str] | None = None) -> None:
        self._ast = _compile_selector(selector, namespaces or {})

    def all(self, tree: ParentNode) -> list[ElementNode]:
        """Find all matching elements."""
        return _select(False, tree, self._ast)

    def first(self, tree: ParentNode) -> ElementNode | None:
        """Find the first matching element."""
        results = _select(True, tree, self._ast)
        return results[0] if results else None

    def matches(self, element: ElementNode) -> bool:
        """Check if the element matches."""
        root = element.root()
        return _match_list(self._ast, element, root if isinstance(root, ParentNode) else element)


def _all_tags(tree: ParentNode) -> list[ElementNode]:
    tags: list[ElementNode] = []
    stack = list(reversed(tree.children))
    while stack:
        current = stack.pop()
        if isinstance(current, ElementNode):
            tags.append(current)
            stack.extend(reversed(current.children))
    return tags


def _compile_attr_value(op: str, value: str | None, insensitive: bool) -> re.Pattern[str] | None:
    if value is None:
        return None
    flags = re.IGNORECASE if insensitive else 0
    value = re.escape(_unescape(value))
    match op:
        case '~':
            return re.compile(rf'(?:^|\s+){value}(?:\s+|$)', flags)
        case '|':
            return re.compile(rf'^{value}(?:-|$)', flags)
        case '*':
            return re.compile(value, flags)
        case '^':
            return re.compile(rf'^{value}', flags)
        case '$':
            return re.compile(rf'{value}$', flags)
        case _:
            return re.compile(rf'^{value}$', flags)


def _compile_equation(values: str | None) -> tuple[int, int]:
    if values is None:
        return 0, 0
    if re.fullmatch(r'\s*even\s*', values, re.IGNORECASE):
        return 2, 0
    if re.fullmatch(r'\s*odd\s*', values, re.IGNORECASE):
        return 2, 1
    if (num := re.fullmatch(r'\s*([+-]?\d+)\s*', values)) is not None:
        return 0, int(num.group(1))
    if (complex_ := re.fullmatch(r'\s*([+-]?(?:\d+)?)?n\s*([+-]\s*\d+)?\s*', values, re.IGNORECASE)) is None:
        return 0, 0
    first = complex_.group(1) or '1'
    second = (complex_.group(2) or '0').replace(' ', '')
    return (-1 if first == '-' else 1 if first == '+' else int(first)), int(second)


def _compile_pseudo_class(name: str, args: str | None, namespaces: dict[str, str]) -> _PseudoClass:
    name = name.lower()
    if name == 'text':
        args = args or ''
        if (match := re.fullmatch(r'/(.+)/(i)?', args)) is not None:
            return _PseudoClass('text', regex=re.compile(match.group(1), re.IGNORECASE if match.group(2) else 0))
        return _PseudoClass('text', regex=re.compile(re.escape(args), re.IGNORECASE))
    if name in ('has', 'is', 'not'):
        return _PseudoClass(name, selectors=_compile_selector(args or '', namespaces))
    if name in _NTH:
        return _PseudoClass(name, equation=_compile_equation(args))
    if name in _SHORTCUTS:
        return _PseudoClass(_SHORTCUTS[name], equation=(0, 1))
    if name in _PLAIN:
        return _PseudoClass(name)
    # Unknown pseudo-classes never match
    return _PseudoClass('nth-child', equation=(0, 0))


def _compile_selector(selector: str, namespaces: dict[str, str]) -> _SelectorList:
    group: _SelectorList = [[]]
    text = selector.strip()
    pos = 0
    while pos < len(text):
        complex_ = group[-1]
        if not complex_ or not isinstance(complex_[-1], _Compound):
            complex_.append(_Compound())
        last = complex_[-1]
        assert isinstance(last, _Compound)

        # Separator
        if (match := _SEPARATOR_RE.match(text, pos)) is not None and match.end() > pos:
            group.append([])

        # Combinator
        elif (match := _COMBINATOR_RE.match(text, pos)) is not None:
            if not last.simples:
                last.simples.append(_PseudoClass('scope'))
            complex_.append(_Combinator(match.group(1)))  # pyright: ignore[reportArgumentType]

        # Descendant combinator
        elif (match := _DESCENDANT_RE.match(text, pos)) is not None:
            if not last.simples:
                last.simples.append(_PseudoClass('scope'))
            complex_.append(_Combinator(' '))

        # Class or ID
        elif (match := _CLASS_ID_RE.match(text, pos)) is not None:
            if match.group(1) == '#':
                last.simples.append(_Attr('id', _compile_attr_value('', match.group(2), False)))
            else:
                last.simples.append(_Attr('class', _compile_attr_value('~', match.group(2), False)))

        # Attribute
        elif (match := _ATTR_RE.match(text, pos)) is not None:
            value = next((v for v in match.group(3, 4, 5) if v is not None), None)
            insensitive = match.group(6) is not None
            last.simples.append(
                _Attr(_unescape(match.group(1)), _compile_attr_value(match.group(2) or '', value, insensitive))
            )

        # Pseudo-class
        elif (match := _PC_RE.match(text, pos)) is not None:
            last.simples.append(_compile_pseudo_class(match.group(1), match.group(2), namespaces))

        # Tag
        elif (match := _TAG_RE.match(text, pos)) is not None:
            tag = match.group(0)

            # "A|E" (namespace alias, "*|E" for any namespace and "|E" for no namespace)
            namespace: str | None = None
            if (ns := re.match(r'^([^|]*)\|', tag)) is not None:
                tag = tag[ns.end() :]
                alias = ns.group(1)
                if alias == '':
                    namespace = ''
                elif alias != '*':
                    if alias not in namespaces:
                        return []
                    namespace = namespaces[alias]

            name = None if tag == '*' else re.compile(r'(?:^|:)' + re.escape(_unescape(tag)) + '$')
            last.simples.append(_Tag(name, namespace))

        else:
            raise ValueError(f'Unknown CSS selector: {text}')

        pos = match.end()

    return group


def _evaluate(group: _SelectorList, tree: ParentNode, scope: ParentNode, pool: list[ParentNode]) -> list[ParentNode]:
    results: list[ParentNode] = []
    seen: set[int] = set()
    for selector in group:
        for node in _evaluate_one(selector, tree, scope, pool):
            if id(node) not in seen:
                seen.add(id(node))
                results.append(node)
    return results


def _evaluate_one(selector: _Complex, tree: ParentNode, scope: ParentNode, pool: list[ParentNode]) -> list[ParentNode]:
    if not selector or not isinstance(first := selector[0], _Compound):
        return []
    candidates = [node for node in pool if _match_compound(first, node, scope)]
    for index in range(1, len(selector) - 1, 2):
        combinator, compound = selector[index], selector[index + 1]
        if not isinstance(combinator, _Combinator) or not isinstance(compound, _Compound):
            return []
        candidates = _unique(
            candidate
            for node in candidates
            for candidate in _step_forward(combinator.value, node)
            if _match_compound(compound, candidate, scope)
        )
    return candidates


def _is_scoped(selector: _Complex) -> bool:
    for part in selector:
        if not isinstance(part, _Compound):
            continue
        for simple in part.simples:
            if not isinstance(simple, _PseudoClass):
                continue
            if simple.name == 'scope':
                return True
            if simple.name in ('has', 'is', 'not') and any(_is_scoped(s) for s in simple.selectors):
                return True
    return False


def _match_attr(selector: _Attr, current: ElementNode) -> bool:
    if selector.name not in current.attrs:
        return False
    if (value := current.attrs[selector.name]) is None:
        return selector.value is None
    return selector.value is None or selector.value.search(value) is not None


def _match_compound(compound: _Compound, current: ParentNode, scope: ParentNode) -> bool:
    # The root might be the scope
    if not isinstance(current, ElementNode):
        return current is scope and all(
            isinstance(simple, _PseudoClass) and simple.name == 'scope' for simple in compound.simples
        )

    for simple in compound.simples:
        if isinstance(simple, _Tag):
            if simple.name is not None and simple.name.search(current.tag) is None:
                return False
            if simple.namespace is not None and not _match_namespace(simple.namespace, current):
                return False
        elif isinstance(simple, _Attr):
            if not _match_attr(simple, current):
                return False
        elif not _match_pseudo_class(simple, current, scope):
            return False
    return True


def _match_list(group: _SelectorList, current: ElementNode, scope: ParentNode) -> bool:
    return any(_match_one(selector, current, scope) for selector in group)


def _match_namespace(namespace: str, current: ElementNode) -> bool:
    prefix = re.match(r'^([^:]+):', current.tag)
    attr = 'xmlns' if prefix is None else f'xmlns:{prefix.group(1)}'
    node: Node | None = current
    while isinstance(node, ElementNode):
        if attr in node.attrs:
            return (node.attrs[attr] or '') == namespace
        node = node.parent
    # Failing to match yields true if searching for no namespace, false otherwise
    return namespace == ''


def _match_one(selector: _Complex, current: ElementNode, scope: ParentNode) -> bool:
    parts = list(reversed(selector))
    if not parts or not isinstance(first := parts[0], _Compound) or not _match_compound(first, current, scope):
        return False
    candidates: list[ParentNode] = [current]
    for index in range(1, len(parts) - 1, 2):
        combinator, compound = parts[index], parts[index + 1]
        if not isinstance(combinator, _Combinator) or not isinstance(compound, _Compound):
            return False
        candidates = _unique(
            candidate
            for node in candidates
            for candidate in _step_back(combinator.value, node, scope)
            if _match_compound(compound, candidate, scope)
        )
        if not candidates:
            return False
    return True


def _match_pseudo_class(simple: _PseudoClass, current: ElementNode, scope: ParentNode) -> bool:
    match simple.name:
        case 'scope':
            return current is scope
        case 'not':
            return not _match_list(simple.selectors, current, scope)
        case 'is':
            return _match_list(simple.selectors, current, scope)
        case 'has':
            return bool(_select(True, current, simple.selectors))
        case 'root':
            return current.parent is not None and current.parent is current.root()
        case 'empty':
            return not any(not isinstance(node, CommentNode | PINode) for node in current.children)
        case 'checked':
            return 'checked' in current.attrs or 'selected' in current.attrs
        case 'text':
            regex = simple.regex
            return regex is not None and any(
                isinstance(node, TextNode) and regex.search(node.value) is not None for node in current.children
            )
        case 'any-link' | 'link' | 'visited':
            return current.tag in ('a', 'area', 'link') and 'href' in current.attrs
        case 'only-child' | 'only-of-type':
            siblings = _sibling_elements(current, simple.name == 'only-of-type')
            return len(siblings) == 1
        case _:
            siblings = _sibling_elements(current, simple.name.endswith('of-type'))
            index = next(i for i, node in enumerate(siblings) if node is current)
            if 'last' in simple.name:
                index = len(siblings) - index - 1
            a, b = simple.equation
            delta = index + 1 - b
            if delta == 0:
                return True
            return a != 0 and (delta < 0) == (a < 0) and delta % a == 0


def _select(one: bool, scope: ParentNode, group: _SelectorList) -> list[ElementNode]:
    # Scoped selectors require the whole tree to be searched
    tree = scope
    if any(_is_scoped(selector) for selector in group):
        group = [s if _is_scoped(s) else [_Compound([_PseudoClass('scope')]), _Combinator(' '), *s] for s in group]
        root = scope.root()
        tree = root if isinstance(root, ParentNode) else scope

    # Pool includes tree so ":scope" can match it, but results exclude it
    tags = _all_tags(tree)
    pool: list[ParentNode] = [tree, *tags]
    matches = {id(node) for node in _evaluate(group, tree, scope, pool)}
    results: list[ElementNode] = []
    for node in tags:
        if id(node) in matches:
            if one:
                return [node]
            results.append(node)
    return results


def _sibling_elements(current: ElementNode, of_type: bool) -> list[ElementNode]:
    if current.parent is None:
        return [current]
    siblings = [node for node in current.parent.children if isinstance(node, ElementNode)]
    return [node for node in siblings if node.tag == current.tag] if of_type else siblings


def _step_back(combinator: str, node: ParentNode, scope: ParentNode) -> list[ParentNode]:
    # " " (ancestors) and ">" (parent only)
    if combinator in (' ', '>'):
        ancestors: list[ParentNode] = []
        current = node
        while current is not scope and isinstance(current, ElementNode) and current.parent is not None:
            current = current.parent
            ancestors.append(current)
            if combinator == '>' or current is scope:
                break
        return ancestors

    # "~" (preceding siblings) and "+" (immediately preceding)
    preceding, _ = node.siblings()
    if combinator == '+':
        return [preceding[-1]] if preceding else []
    return list(preceding)


def _step_forward(combinator: str, node: ParentNode) -> list[ElementNode]:
    # " " (descendants)
    if combinator == ' ':
        return _all_tags(node)

    # ">" (children only)
    if combinator == '>':
        return [child for child in node.children if isinstance(child, ElementNode)]

    # "~" (following siblings) and "+" (immediately following)
    _, following = node.siblings()
    if combinator == '+':
        return following[:1]
    return following


def _unescape(value: str) -> str:
    # Remove escaped newlines, unescape Unicode characters and remove backslashes
    value = value.replace('\\\n', '')
    value = re.sub(r'\\([0-9a-fA-F]{1,6})\s?', lambda match: chr(int(match.group(1), 16)), value)
    return value.replace('\\', '')


def _unique(nodes: Iterable[ParentNode]) -> list[ParentNode]:
    seen: set[int] = set()
    result: list[ParentNode] = []
    for node in nodes:
        if id(node) not in seen:
            seen.add(id(node))
            result.append(node)
    return result
