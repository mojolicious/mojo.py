"""Minimalistic HTML/XML DOM parser with CSS selectors."""

import re
from collections.abc import Mapping
from typing import Any

from mojolicious.dom.css import Selector
from mojolicious.dom.nodes import (
    CDATANode,
    CommentNode,
    DoctypeNode,
    ElementNode,
    Node,
    ParentNode,
    PINode,
    RootNode,
    TextNode,
)
from mojolicious.dom.parser import CODE, parse
from mojolicious.util import Markup

type Content = str | DOM
type FormValue = str | list[str] | None
type Attrs = dict[str, str | None]
type ValueNode = TextNode | CDATANode | CommentNode | DoctypeNode | PINode

_NAME_RE = re.compile(r'[^\s"\'<>/=\x00-\x1f\x7f]+')

_TYPES: dict[type[Node], str] = {
    RootNode: 'root',
    ElementNode: 'tag',
    TextNode: 'text',
    CDATANode: 'cdata',
    CommentNode: 'comment',
    DoctypeNode: 'doctype',
    PINode: 'pi',
}

__all__ = ['DOM']


class DOM:
    """HTML/XML DOM parser with CSS selector support, it handles all kinds of broken markup.

    XML mode is detected automatically for documents starting with an XML declaration. Most methods work with
    elements, but text, comment, CDATA, doctype, and processing instruction nodes can be reached with
    `child_nodes()` and friends too.

    >>> dom = DOM('<div><p id="a">Test</p><p id="b">123</p></div>')
    >>> dom.at('#b').text()
    '123'
    >>> [p.attr['id'] for p in dom.find('p')]
    ['a', 'b']
    >>> dom.at('div p').append('<p id="c">456</p>')
    """

    __slots__ = ('_node', 'xml')

    def __init__(self, markup: str = '', *, xml: bool | None = None) -> None:
        if xml is None:
            xml = re.match(r'^\ufeff?\s*<\?xml[\s?]', markup, re.IGNORECASE) is not None
        self.xml = xml
        self._node: Node = parse(markup, xml)

    def __repr__(self) -> str:
        return f'<DOM {self.tag or self.type}>'

    def __str__(self) -> str:
        return self._node.serialize(self.xml)

    def __html__(self) -> str:
        return str(self)

    @classmethod
    def new_tag(cls, name: str, content: str | None = None, /, **attrs: Any) -> 'DOM':
        """Generate a new element, content is escaped unless it is `Markup`.

        Attribute names have a trailing underscore removed (`class_`) and other underscores replaced with dashes
        (`aria_label`), `data={...}` generates `data-*` attributes, `True` generates a boolean attribute, and
        `False` or `None` removes it.

        >>> str(DOM.new_tag('div', 'Hello', class_='greeting', data={'id': 23}))
        '<div class="greeting" data-id="23">Hello</div>'
        """
        processed: Attrs = {}
        for key, value in attrs.items():
            if key == 'data' and isinstance(value, Mapping):
                for data_key, data_value in value.items():  # pyright: ignore[reportUnknownVariableType]
                    processed[f'data-{_attr_name(str(data_key)).lower()}'] = str(data_value)  # pyright: ignore[reportUnknownArgumentType]
            elif value is True:
                processed[_attr_name(key)] = None
            elif value is not None and value is not False:
                processed[_attr_name(key)] = str(value)

        # Names cannot be escaped, so names from user input, like "data" keys, must not be able to inject markup
        for value in (name, *processed):
            if _NAME_RE.fullmatch(value) is None:
                raise ValueError(f'Invalid tag or attribute name "{value}"')

        element = ElementNode(name, processed)
        if content is not None:
            element.append_child(TextNode(str(content), raw=isinstance(content, Markup)))
        root = RootNode()
        root.append_child(element)
        return cls._wrap(root, False)

    # Navigation

    def ancestors(self, selector: str | None = None) -> list['DOM']:
        """All ancestor elements, optionally filtered by a CSS selector."""
        return self._filter(selector, self._node.ancestors())

    def at(self, selector: str, namespaces: dict[str, str] | None = None) -> 'DOM | None':
        """Find the first descendant element matching the CSS selector."""
        if not isinstance(node := self._node, ParentNode):
            return None
        element = Selector(selector, namespaces).first(node)
        return None if element is None else self._wrap(element, self.xml)

    def child_nodes(self) -> list['DOM']:
        """All child nodes, including text and comments."""
        return [self._wrap(node, self.xml) for node in self._children()]

    def children(self, selector: str | None = None) -> list['DOM']:
        """All child elements, optionally filtered by a CSS selector."""
        return self._filter(selector, [node for node in self._children() if isinstance(node, ElementNode)])

    def descendant_nodes(self) -> list['DOM']:
        """All descendant nodes, including text and comments, in document order."""
        nodes: list[DOM] = []
        stack = list(reversed(self._children()))
        while stack:
            node = stack.pop()
            nodes.append(self._wrap(node, self.xml))
            if isinstance(node, ParentNode):
                stack.extend(reversed(node.children))
        return nodes

    def find(self, selector: str, namespaces: dict[str, str] | None = None) -> list['DOM']:
        """Find all descendant elements matching the CSS selector.

        >>> [a.attr['href'] for a in dom.find('a[href]')]
        """
        if not isinstance(node := self._node, ParentNode):
            return []
        return [self._wrap(element, self.xml) for element in Selector(selector, namespaces).all(node)]

    def following(self, selector: str | None = None) -> list['DOM']:
        """All sibling elements after this element, optionally filtered by a CSS selector."""
        return self._filter(selector, self._node.siblings()[1])

    def following_nodes(self) -> list['DOM']:
        """All sibling nodes after this node, including text and comments."""
        if (parent := self._node.parent) is None:
            return []
        index = parent.children.index(self._node)
        return [self._wrap(node, self.xml) for node in parent.children[index + 1 :]]

    def matches(self, selector: str, namespaces: dict[str, str] | None = None) -> bool:
        """Check if this element matches the CSS selector."""
        node = self._node
        return isinstance(node, ElementNode) and Selector(selector, namespaces).matches(node)

    def next(self) -> 'DOM | None':
        """Next sibling element."""
        return self._sibling(1, elements=True)

    def next_node(self) -> 'DOM | None':
        """Next sibling node, including text and comments."""
        return self._sibling(1, elements=False)

    def parent(self) -> 'DOM | None':
        """Parent of this element."""
        parent = self._node.parent
        return None if parent is None else self._wrap(parent, self.xml)

    def preceding(self, selector: str | None = None) -> list['DOM']:
        """All sibling elements before this element, optionally filtered by a CSS selector."""
        return self._filter(selector, self._node.siblings()[0])

    def preceding_nodes(self) -> list['DOM']:
        """All sibling nodes before this node, including text and comments."""
        if (parent := self._node.parent) is None:
            return []
        index = parent.children.index(self._node)
        return [self._wrap(node, self.xml) for node in parent.children[:index]]

    def previous(self) -> 'DOM | None':
        """Previous sibling element."""
        return self._sibling(-1, elements=True)

    def previous_node(self) -> 'DOM | None':
        """Previous sibling node, including text and comments."""
        return self._sibling(-1, elements=False)

    def root(self) -> 'DOM':
        """Root node of the tree."""
        root = self._node.root()
        return self._wrap(root if isinstance(root, ParentNode) else self._node, self.xml)

    # Content

    @property
    def attr(self) -> Attrs:
        """Attributes of this element, changes are reflected in the tree, boolean attributes have the value `None`."""
        return self._node.attrs if isinstance(self._node, ElementNode) else {}

    def content(self) -> str:
        """Markup of the content of this element, or the raw value of other nodes."""
        if isinstance(node := self._node, ParentNode):
            return ''.join(child.serialize(self.xml) for child in node.children)
        return _value(node).value

    def namespace(self) -> str | None:
        """Namespace URI of this element."""
        node = self._node
        if not isinstance(node, ElementNode):
            return None
        prefix = node.tag.split(':', 1)[0] if ':' in node.tag else None
        for element in [node, *node.ancestors()]:
            if prefix is not None:
                if (value := element.attrs.get(f'xmlns:{prefix}')) is not None:
                    return value
            elif (value := element.attrs.get('xmlns')) is not None:
                return value
        return None

    def selector(self) -> str | None:
        """Unique CSS selector for this element."""
        node = self._node
        if not isinstance(node, ElementNode):
            return None
        parts = [f'{e.tag}:nth-child({len(e.siblings()[0]) + 1})' for e in [node, *node.ancestors()]]
        return ' > '.join(reversed(parts))

    @property
    def tag(self) -> str | None:
        """Tag name of this element."""
        return self._node.tag if isinstance(self._node, ElementNode) else None

    @tag.setter
    def tag(self, name: str) -> None:
        if isinstance(self._node, ElementNode):
            self._node.tag = name

    def text(self, *, recursive: bool = False) -> str:
        """Text content of this element, with `recursive` the text of all descendants is included too (except for
        `script` and `style` elements in HTML)."""
        buffer: list[str] = []
        stack: list[Node] = list(reversed(self._children()))
        while stack:
            node = stack.pop()
            if isinstance(node, TextNode | CDATANode):
                buffer.append(node.value)
            elif recursive and isinstance(node, ElementNode) and (self.xml or node.tag not in CODE):
                stack.extend(reversed(node.children))
        return ''.join(buffer)

    @property
    def type(self) -> str:
        """Node type, `root`, `tag`, `text`, `comment`, `cdata`, `doctype`, or `pi`."""
        return _TYPES[type(self._node)]

    def val(self) -> FormValue:
        """Value of a form element (`button`, `input`, `option`, `select`, or `textarea`)."""
        tag, attrs = self.tag, self.attr
        value = attrs.get('value')
        if tag == 'option':
            return self.text() if value is None else value
        if tag == 'input' and attrs.get('type') in ('radio', 'checkbox'):
            return 'on' if value is None else value
        if tag == 'textarea':
            return self.text()
        if tag != 'select':
            return value

        options = self.find('option:checked:not([disabled], optgroup[disabled] option)')
        values = [value for option in options if isinstance(value := option.val(), str)]
        if 'multiple' in attrs:
            return values or None
        return values[-1] if values else None

    # Manipulation

    def append(self, content: Content) -> 'DOM':
        """Append HTML/XML after this element."""
        self._add_sibling(self._parse(content), before=False)
        return self

    def append_content(self, content: Content) -> 'DOM':
        """Append HTML/XML to the content of this element, or raw text to the value of other nodes."""
        if not isinstance(node := self._node, ParentNode):
            _value(node).value += str(content)
            return self
        for child in list(self._parse(content).children):
            node.append_child(_unraw(child, node))
        return self

    def prepend(self, content: Content) -> 'DOM':
        """Prepend HTML/XML before this element."""
        self._add_sibling(self._parse(content), before=True)
        return self

    def prepend_content(self, content: Content) -> 'DOM':
        """Prepend HTML/XML to the content of this element, or raw text to the value of other nodes."""
        if not isinstance(node := self._node, ParentNode):
            _value(node).value = str(content) + _value(node).value
            return self
        for child in reversed(list(self._parse(content).children)):
            node.insert_child(0, _unraw(child, node))
        return self

    def remove(self) -> None:
        """Remove this element from the tree."""
        self._node.detach()

    def replace(self, content: Content) -> None:
        """Replace this element with HTML/XML."""
        self.prepend(content).remove()

    def replace_content(self, content: Content) -> 'DOM':
        """Replace the content of this element with HTML/XML, or the value of other nodes with raw text."""
        if not isinstance(node := self._node, ParentNode):
            _value(node).value = str(content)
            return self
        for child in list(node.children):
            child.detach()
        return self.append_content(content)

    def strip(self) -> None:
        """Remove this element while preserving its content."""
        node = self._node
        if not isinstance(node, ElementNode) or (parent := node.parent) is None:
            return
        index = parent.children.index(node)
        for offset, child in enumerate(list(node.children)):
            child.detach()
            parent.insert_child(index + offset, _unraw(child, parent))
        node.detach()

    def wrap(self, content: Content) -> 'DOM':
        """Wrap HTML/XML around this element, it is placed in the innermost element of the wrapper."""
        node = self._node
        wrapper = self._parse(content)
        inner = _innermost(wrapper)
        if inner is wrapper or node.parent is None:
            return self
        self._add_sibling(wrapper, before=True)
        node.detach()
        inner.append_child(_unraw(node, inner))
        return self

    def wrap_content(self, content: Content) -> 'DOM':
        """Wrap HTML/XML around the content of this element."""
        node = self._node
        wrapper = self._parse(content)
        inner = _innermost(wrapper)
        if inner is wrapper or not isinstance(node, ParentNode):
            return self
        for child in list(node.children):
            child.detach()
            inner.append_child(_unraw(child, inner))
        for child in list(wrapper.children):
            node.append_child(child)
        return self

    # Internals

    @classmethod
    def _wrap(cls, node: Node, xml: bool) -> 'DOM':
        dom = cls.__new__(cls)
        dom._node = node
        dom.xml = xml
        return dom

    def _children(self) -> list[Node]:
        return self._node.children if isinstance(self._node, ParentNode) else []

    def _add_sibling(self, content: ParentNode, *, before: bool) -> None:
        node = self._node
        if (parent := node.parent) is None:
            return
        index = parent.children.index(node) + (0 if before else 1)
        for offset, child in enumerate(list(content.children)):
            parent.insert_child(index + offset, _unraw(child, parent))

    def _filter(self, selector: str | None, elements: list[ElementNode]) -> list['DOM']:
        if selector is not None:
            elements = Selector(selector).filter(elements)
        return [self._wrap(element, self.xml) for element in elements]

    def _parse(self, content: Content) -> ParentNode:
        if isinstance(content, DOM):
            clone = content._node.clone()
            if isinstance(clone, RootNode):
                return clone
            root = RootNode()
            root.append_child(clone)
            return root
        return parse(content, self.xml)

    def _sibling(self, step: int, *, elements: bool) -> 'DOM | None':
        if (parent := self._node.parent) is None:
            return None
        nodes = parent.children
        index = nodes.index(self._node) + step
        while 0 <= index < len(nodes):
            if not elements or isinstance(nodes[index], ElementNode):
                return self._wrap(nodes[index], self.xml)
            index += step
        return None


def _attr_name(name: str) -> str:
    return name.rstrip('_').replace('_', '-')


def _value(node: Node) -> ValueNode:
    assert isinstance(node, TextNode | CDATANode | CommentNode | DoctypeNode | PINode)
    return node


def _innermost(node: ParentNode) -> ParentNode:
    for child in node.children:
        if isinstance(child, ElementNode):
            return _innermost(child)
    return node


def _unraw(node: Node, parent: ParentNode) -> Node:
    # Raw text is only allowed in "script" and "style" elements
    if isinstance(node, TextNode) and node.raw and not (isinstance(parent, ElementNode) and parent.tag in CODE):
        node.raw = False
    return node
