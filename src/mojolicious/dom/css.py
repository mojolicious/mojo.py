"""CSS selector engine."""

import re
from collections.abc import Callable
from contextvars import ContextVar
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

    >>> Selector('div > p.intro').first(parse('<div><p class="intro">Hello</p></div>', False))
    """

    def __init__(self, selector: str, namespaces: dict[str, str] | None = None) -> None:
        self._ast = _compile_selector(selector, namespaces or {})

    def all(self, tree: ParentNode) -> list[ElementNode]:
        """Find all matching elements."""
        return _with_cache(lambda: _select(False, tree, self._ast))

    def filter(self, elements: list[ElementNode]) -> list[ElementNode]:
        """Find all matching elements in a list of elements from the same tree."""
        if not elements:
            return []
        scope = _scope(elements[0])
        return _with_cache(lambda: [element for element in elements if _match_list(self._ast, element, scope)])

    def first(self, tree: ParentNode) -> ElementNode | None:
        """Find the first matching element."""
        results = _with_cache(lambda: _select(True, tree, self._ast))
        return results[0] if results else None

    def matches(self, element: ElementNode) -> bool:
        """Check if the element matches."""
        return bool(self.filter([element]))


@dataclass(slots=True)
class _Nearest:
    """Search for the first (or last) match in a list of siblings, that continues where it stopped the last time."""

    next: int
    match: int | None = None


class _Cache:
    """Sibling positions and the results of combinators, collected once for the duration of a selection.

    Selectors like "p + p", ":nth-child()", ":not(div p)" or ":has(p)" do not have to collect them again for every
    element (which would be quadratic).

    The keys are ids, because neither the tree nor the compiled selector can change or go away during a selection.
    """

    def __init__(self) -> None:
        self.ancestors: dict[tuple[int, int, int, int], bool] = {}
        self.descendants: dict[tuple[int, int, int], bool] = {}
        self.following: dict[tuple[int, int, int], _Nearest] = {}
        self.parents: dict[tuple[int, int, int, int], bool] = {}
        self.preceding: dict[tuple[int, int, int, int], _Nearest] = {}
        self._siblings: dict[tuple[int, bool], dict[str | None, tuple[list[ElementNode], dict[int, int]]]] = {}

    def position(self, node: ElementNode, of_type: bool = False) -> tuple[list[ElementNode], int]:
        """Get the sibling elements, optionally of the same type, and the index of the node.

        The node itself is included.
        """
        if (parent := node.parent) is None:
            return [node], 0
        key = (id(parent), of_type)
        if (groups := self._siblings.get(key)) is None:
            # Grouped by type in one pass, so many different types do not have to be collected one by one
            groups = self._siblings[key] = {}
            for child in parent.children:
                if isinstance(child, ElementNode):
                    siblings, index = groups.setdefault(child.tag if of_type else None, ([], {}))
                    index[id(child)] = len(siblings)
                    siblings.append(child)
        siblings, index = groups[node.tag if of_type else None]
        return siblings, index[id(node)]


_CACHE: ContextVar[_Cache] = ContextVar('_CACHE')


def _with_cache[T](fn: Callable[[], T]) -> T:
    token = _CACHE.set(_Cache())
    try:
        return fn()
    finally:
        _CACHE.reset(token)


def _all_tags(tree: ParentNode, seen: set[int] | None = None) -> list[ElementNode]:
    tags: list[ElementNode] = []
    stack = list(reversed(tree.children))
    while stack:
        current = stack.pop()
        if not isinstance(current, ElementNode) or (seen is not None and id(current) in seen):
            continue
        if seen is not None:
            seen.add(id(current))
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
            return re.compile(rf'(?:^|\s){value}(?:\s|$)', flags)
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
        # The following siblings of a node include those of all later siblings, so only the earliest node of every
        # parent needs to be expanded, otherwise "p ~ p" would be quadratic
        nodes = _earliest(candidates) if combinator.value == '~' else candidates
        candidates = list[ParentNode]()
        seen: set[int] = set()
        for node in nodes:
            for candidate in _step_forward(combinator.value, node, seen):
                if _match_compound(compound, candidate, scope):
                    candidates.append(candidate)
    return candidates


def _earliest(nodes: list[ParentNode]) -> list[ParentNode]:
    cache = _CACHE.get()
    earliest: dict[int, tuple[ParentNode, int]] = {}
    for node in nodes:
        if not isinstance(node, ElementNode) or node.parent is None:
            continue
        _, index = cache.position(node)
        if (previous := earliest.get(id(node.parent))) is None or index < previous[1]:
            earliest[id(node.parent)] = (node, index)
    return [node for node, _ in earliest.values()]


def _has(group: _SelectorList, current: ElementNode, scope: ParentNode) -> bool:
    # Selectors can start with ":scope", but if it is used anywhere else the whole tree has to be searched
    if any(_is_scoped(selector) and not _is_relative(selector) for selector in group):
        return bool(_select(True, current, group))
    # Relative selectors continue after ":scope"
    return any(_has_one(selector, current, scope, 2 if _is_relative(selector) else 0) for selector in group)


def _has_descendant(selector: _Complex, current: ParentNode, scope: ParentNode, index: int) -> bool:
    # Iterative, so deeply nested trees don't exceed the recursion limit
    results = _CACHE.get().descendants
    if (result := results.get((id(selector), index, id(current)))) is not None:
        return result
    visited: list[ParentNode] = [current]
    stack = list(reversed(current.children))
    while stack:
        node = stack.pop()
        if not isinstance(node, ElementNode):
            continue
        known = results.get((id(selector), index, id(node)))
        if known or _has_match(selector, node, scope, index):
            # The result is the same for all nodes on the way up
            parent = node.parent
            while parent is not None:
                results[(id(selector), index, id(parent))] = True
                if parent is current:
                    break
                parent = parent.parent
            return True
        if known is None:
            visited.append(node)
            stack.extend(reversed(node.children))
    for node in visited:
        results[(id(selector), index, id(node))] = False
    return False


def _has_match(selector: _Complex, current: ElementNode, scope: ParentNode, index: int) -> bool:
    compound = selector[index]
    if not isinstance(compound, _Compound) or not _match_compound(compound, current, scope):
        return False
    return index == len(selector) - 1 or _has_one(selector, current, scope, index + 2)


def _has_one(selector: _Complex, current: ElementNode, scope: ParentNode, index: int) -> bool:
    """Propagate forward through combinators until every compound has matched at least one element."""
    if index >= len(selector):
        return False
    combinator = selector[index - 1] if index > 0 else None

    # " " (descendants)
    if not isinstance(combinator, _Combinator) or combinator.value == ' ':
        return _has_descendant(selector, current, scope, index)

    # ">" (children only)
    if combinator.value == '>':
        return any(
            isinstance(node, ElementNode) and _has_match(selector, node, scope, index) for node in current.children
        )

    # "+" (immediately following)
    cache = _CACHE.get()
    siblings, position = cache.position(current)
    if combinator.value == '+':
        return position + 1 < len(siblings) and _has_match(selector, siblings[position + 1], scope, index)

    # "~" (following siblings, only the last match matters)
    last = cache.following.setdefault((id(selector), index, id(current.parent)), _Nearest(len(siblings) - 1))
    while last.match is None and last.next > position:
        candidate = last.next
        last.next -= 1
        if _has_match(selector, siblings[candidate], scope, index):
            last.match = candidate
    return last.match is not None and last.match > position


def _is_relative(selector: _Complex) -> bool:
    """Check if the selector starts with ":scope", but does not use it anywhere else."""
    if len(selector) < 2 or not isinstance(first := selector[0], _Compound) or len(first.simples) != 1:
        return False
    simple = first.simples[0]
    return isinstance(simple, _PseudoClass) and simple.name == 'scope' and not _is_scoped(selector[1:])


def _is_scoped(selector: _Complex) -> bool:
    for part in selector:
        if not isinstance(part, _Compound):
            continue
        for simple in part.simples:
            if not isinstance(simple, _PseudoClass):
                continue
            if simple.name == 'scope':
                return True
            # ":has" has its own scope
            if simple.name in ('is', 'not') and any(_is_scoped(s) for s in simple.selectors):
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


def _match_one(selector: _Complex, current: ParentNode, scope: ParentNode, index: int | None = None) -> bool:
    """Match the rightmost compound, then propagate backward through combinators."""
    if index is None:
        index = len(selector) - 1
    if index < 0 or not isinstance(compound := selector[index], _Compound):
        return False
    if not _match_compound(compound, current, scope):
        return False
    if index == 0:
        return True
    if not isinstance(current, ElementNode) or not isinstance(combinator := selector[index - 1], _Combinator):
        return False
    index -= 2

    # " " (ancestors)
    if combinator.value == ' ':
        return _match_ancestor(selector, current, scope, index)

    # ">" (parent only)
    if (parent := current.parent) is None:
        return False
    if combinator.value == '>':
        return _match_parent(selector, parent, scope, index)

    # "+" (immediately preceding)
    cache = _CACHE.get()
    siblings, position = cache.position(current)
    if combinator.value == '+':
        return position > 0 and _match_one(selector, siblings[position - 1], scope, index)

    # "~" (preceding siblings, only the first match matters)
    first = cache.preceding.setdefault((id(selector), index, id(scope), id(parent)), _Nearest(0))
    while first.match is None and first.next < position:
        candidate = first.next
        first.next += 1
        if _match_one(selector, siblings[candidate], scope, index):
            first.match = candidate
    return first.match is not None and first.match < position


def _match_ancestor(selector: _Complex, current: ParentNode, scope: ParentNode, index: int) -> bool:
    # The result is the same for all nodes on the way up to the closest match
    results = _CACHE.get().ancestors
    visited: list[ParentNode] = []
    node = current
    while (result := results.get((id(selector), index, id(scope), id(node)))) is None:
        visited.append(node)
        if (parent := node.parent) is None:
            result = False
            break
        if _match_parent(selector, parent, scope, index):
            result = True
            break
        node = parent
    for node in visited:
        results[(id(selector), index, id(scope), id(node))] = result
    return result


def _match_parent(selector: _Complex, current: ParentNode, scope: ParentNode, index: int) -> bool:
    # Only once for all children
    results = _CACHE.get().parents
    key = (id(selector), index, id(scope), id(current))
    if (result := results.get(key)) is None:
        result = results[key] = _match_one(selector, current, scope, index)
    return result


def _match_pseudo_class(simple: _PseudoClass, current: ElementNode, scope: ParentNode) -> bool:
    match simple.name:
        case 'scope':
            return current is scope
        case 'not':
            return not _match_list(simple.selectors, current, scope)
        case 'is':
            return _match_list(simple.selectors, current, scope)
        case 'has':
            return _has(simple.selectors, current, scope)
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
            siblings, _ = _CACHE.get().position(current, simple.name == 'only-of-type')
            return len(siblings) == 1
        case _:
            siblings, index = _CACHE.get().position(current, simple.name.endswith('of-type'))
            if 'last' in simple.name:
                index = len(siblings) - index - 1
            a, b = simple.equation
            delta = index + 1 - b
            if delta == 0:
                return True
            return a != 0 and (delta < 0) == (a < 0) and delta % a == 0


def _scope(node: ParentNode) -> ParentNode:
    root = node.root()
    return root if isinstance(root, ParentNode) else node


def _select(one: bool, scope: ParentNode, group: _SelectorList) -> list[ElementNode]:
    # Scoped selectors require the whole tree to be searched, unless they are relative to the scope
    tree = scope
    if any(_is_scoped(selector) for selector in group):
        group = [s if _is_scoped(s) else [_Compound([_PseudoClass('scope')]), _Combinator(' '), *s] for s in group]
        if not all(_is_relative(selector) for selector in group):
            tree = _scope(scope)
        elif any(isinstance(part := selector[1], _Combinator) and part.value in '+~' for selector in group):
            tree = scope.parent or scope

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


def _step_forward(combinator: str, node: ParentNode, seen: set[int]) -> list[ElementNode]:
    # " " (descendants, only once for nested nodes)
    if combinator == ' ':
        return _all_tags(node, seen)

    # ">" (children only)
    if combinator == '>':
        return [child for child in node.children if isinstance(child, ElementNode)]

    # "~" (following siblings) and "+" (immediately following)
    if not isinstance(node, ElementNode) or node.parent is None:
        return []
    siblings, index = _CACHE.get().position(node)
    return siblings[index + 1 : index + 2] if combinator == '+' else siblings[index + 1 :]


def _unescape(value: str) -> str:
    # Remove escaped newlines, unescape Unicode characters and remove backslashes
    value = value.replace('\\\n', '')
    value = re.sub(r'\\([0-9a-fA-F]{1,6})\s?', lambda match: chr(int(match.group(1), 16)), value)
    return value.replace('\\', '')
