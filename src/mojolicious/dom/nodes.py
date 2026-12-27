"""DOM nodes."""

# HTML elements without end tags
EMPTY = frozenset(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'keygen', 'link', 'menuitem', 'meta',
                   'param', 'source', 'track', 'wbr'])  # fmt: skip

_ESCAPE = str.maketrans({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})


def xml_escape(value: str) -> str:
    """Escape the special XML characters."""
    return value.translate(_ESCAPE)


class Node:
    """Base class for all nodes."""

    __slots__ = ('parent',)

    def __init__(self) -> None:
        self.parent: ParentNode | None = None

    def ancestors(self) -> list['ElementNode']:
        """All ancestor elements, starting with the closest one."""
        ancestors: list[ElementNode] = []
        current = self.parent
        while isinstance(current, ElementNode):
            ancestors.append(current)
            current = current.parent
        return ancestors

    def clone(self) -> 'Node':
        raise NotImplementedError

    def detach(self) -> None:
        """Remove the node from its parent."""
        if self.parent is not None:
            self.parent.children.remove(self)
            self.parent = None

    def root(self) -> 'Node':
        """Get the root node of the tree."""
        node: Node = self
        while node.parent is not None:
            node = node.parent
        return node

    def siblings(self) -> tuple[list['ElementNode'], list['ElementNode']]:
        """Preceding and following sibling elements."""
        preceding: list[ElementNode] = []
        following: list[ElementNode] = []
        if self.parent is None:
            return preceding, following
        active = preceding
        for sibling in self.parent.children:
            if sibling is self:
                active = following
            elif isinstance(sibling, ElementNode):
                active.append(sibling)
        return preceding, following

    def serialize(self, xml: bool) -> str:
        raise NotImplementedError


class TextNode(Node):
    """Text, `raw` text is not escaped (like the content of `script` and `style` elements)."""

    __slots__ = ('raw', 'value')

    def __init__(self, value: str, raw: bool = False) -> None:
        super().__init__()
        self.value = value
        self.raw = raw

    def clone(self) -> 'TextNode':
        return TextNode(self.value, self.raw)

    def serialize(self, xml: bool) -> str:
        return self.value if self.raw else xml_escape(self.value)


class _ValueNode(Node):
    __slots__ = ('value',)
    _start = ''
    _end = ''

    def __init__(self, value: str) -> None:
        super().__init__()
        self.value = value

    def clone(self) -> Node:
        return type(self)(self.value)

    def serialize(self, xml: bool) -> str:
        return f'{self._start}{self.value}{self._end}'


class CDATANode(_ValueNode):
    """CDATA section."""

    __slots__ = ()
    _start = '<![CDATA['
    _end = ']]>'


class CommentNode(_ValueNode):
    """Comment."""

    __slots__ = ()
    _start = '<!--'
    _end = '-->'


class DoctypeNode(_ValueNode):
    """Document type declaration."""

    __slots__ = ()
    _start = '<!DOCTYPE '
    _end = '>'


class PINode(_ValueNode):
    """Processing instruction."""

    __slots__ = ()
    _start = '<?'
    _end = '?>'


class ParentNode(Node):
    """Node with children."""

    __slots__ = ('children',)

    def __init__(self) -> None:
        super().__init__()
        self.children: list[Node] = []

    def append_child(self, node: Node) -> None:
        self.children.append(node)
        node.parent = self

    def insert_child(self, index: int, node: Node) -> None:
        self.children.insert(index, node)
        node.parent = self

    def insert_text(self, text: str) -> None:
        """Append text, merging it with a preceding text node if possible."""
        if self.children and isinstance(last := self.children[-1], TextNode) and not last.raw:
            last.value += text
        else:
            self.append_child(TextNode(text))

    def clone(self) -> 'ParentNode':
        # Iterative, so deeply nested trees don't exceed the recursion limit
        root = self._shallow_clone()
        stack: list[tuple[ParentNode, ParentNode]] = [(self, root)]
        while stack:
            original, copy = stack.pop()
            for child in original.children:
                if isinstance(child, ParentNode):
                    child_copy = child._shallow_clone()
                    stack.append((child, child_copy))
                else:
                    child_copy = child.clone()
                copy.append_child(child_copy)
        return root

    def serialize(self, xml: bool) -> str:
        # Iterative, so deeply nested trees don't exceed the recursion limit (strings on the stack are end tags)
        parts: list[str] = []
        stack: list[Node | str] = [self]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, ElementNode):
                parts.append(item.start_tag(xml))
                if item.children:
                    stack.append(f'</{item.tag}>')
                    stack.extend(reversed(item.children))
            elif isinstance(item, ParentNode):
                stack.extend(reversed(item.children))
            else:
                parts.append(item.serialize(xml))
        return ''.join(parts)

    def _shallow_clone(self) -> 'ParentNode':
        raise NotImplementedError


class RootNode(ParentNode):
    """Root of a document or fragment."""

    __slots__ = ()

    def _shallow_clone(self) -> 'RootNode':
        return RootNode()


class ElementNode(ParentNode):
    """Element with attributes, boolean attributes have the value `None`."""

    __slots__ = ('attrs', 'tag')

    def __init__(self, tag: str, attrs: dict[str, str | None] | None = None) -> None:
        super().__init__()
        self.tag = tag
        self.attrs: dict[str, str | None] = attrs if attrs is not None else {}

    def start_tag(self, xml: bool) -> str:
        """Start tag, it also closes the element if there are no children."""
        parts = ['<', self.tag]
        for name, value in self.attrs.items():
            if value is None:
                parts.append(f' {name}="{name}"' if xml else f' {name}')
            else:
                parts.append(f' {name}="{xml_escape(value)}"')
        if self.children:
            parts.append('>')
        elif xml:
            parts.append(' />')
        else:
            parts.append('>' if self.tag in EMPTY else f'></{self.tag}>')
        return ''.join(parts)

    def _shallow_clone(self) -> 'ElementNode':
        return ElementNode(self.tag, dict(self.attrs))
