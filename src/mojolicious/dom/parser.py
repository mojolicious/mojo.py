"""Relaxed HTML/XML parser, it handles all kinds of broken markup."""

import html
import re

from mojolicious.dom.nodes import (
    EMPTY,
    CDATANode,
    CommentNode,
    DoctypeNode,
    ElementNode,
    ParentNode,
    PINode,
    RootNode,
    TextNode,
)

_NAME_START_CHAR = (
    r':A-Z_a-zÀ-ÖØ-öø-˿Ͱ-ͽͿ-῿‌-‍⁰-↏'
    r'Ⰰ-⿯、-퟿豈-﷏ﷰ-�\U00010000-\U000effff'
)
_NAME_CHAR = _NAME_START_CHAR + r'\-0-9·̀-ͯ‿⁀'
_NAME = f'[{_NAME_START_CHAR}][{_NAME_CHAR}]*'

_TEXT_RE = re.compile(r'[^<]+', re.DOTALL)
_DOCTYPE_RE = re.compile(
    r"""<!DOCTYPE\s*(\w+(?:(?:\s+\w+)?(?:\s+(?:"[^"]*"|'[^']*'))+)?(?:\s+\[.+?\])?\s*)>""", re.DOTALL | re.IGNORECASE
)
_COMMENT_RE = re.compile(r'<!--(.*?)(?:--!?|(?<=<!--)-?(?=>))>', re.DOTALL)
_CDATA_RE = re.compile(r'<!\[CDATA\[(.*?)\]\]>', re.DOTALL | re.IGNORECASE)
_PI_RE = re.compile(r'<\?(.*?)\?>', re.DOTALL)
_TAG_ATTR_RE = re.compile(rf"""\s*({_NAME})(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^>\s]*)))?""", re.DOTALL)
_TAG_END_RE = re.compile(r'\s*(/)?\s*>', re.DOTALL)
_TAG_START_RE = re.compile(rf'<(?:(/)\s*)?({_NAME})', re.DOTALL)

_SCRIPT_NO_LT_RE = re.compile(r'[^<]*', re.DOTALL)
_SCRIPT_NO_LT_OR_DASH_RE = re.compile(r'[^<\-]*', re.DOTALL)
_SCRIPT_CLOSE_RE = re.compile(r'</script(?=[\s/>])[^>]*>?', re.DOTALL | re.IGNORECASE)
_SCRIPT_NESTED_CLOSE_RE = re.compile(r'</script(?=[\s/>])', re.DOTALL | re.IGNORECASE)
_SCRIPT_OPEN_RE = re.compile(r'<script(?=[\s/>])', re.DOTALL | re.IGNORECASE)

# HTML elements that only contain raw text
RAW = frozenset(['script', 'style'])

# HTML elements that only contain raw text and entities
RCDATA = frozenset(['title', 'textarea'])

# HTML elements with optional end tags and elements that break paragraphs
_END = {'body': 'head', 'optgroup': 'optgroup', 'option': 'option'} | {
    tag: 'p'
    for tag in ['address', 'article', 'aside', 'blockquote', 'details', 'dialog', 'div', 'dl', 'fieldset',
                'figcaption', 'figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hgroup', 'hr',
                'main', 'menu', 'nav', 'ol', 'p', 'pre', 'section', 'table', 'ul']
}  # fmt: skip

# Container HTML elements that create their own scope
_SCOPE = frozenset(['math', 'svg'])

# SVG and MathML elements that are HTML integration points
_INTEGRATION = frozenset(['desc', 'foreignobject', 'mi', 'mn', 'mo', 'ms', 'mtext', 'title'])

# HTML elements with optional end tags and scoping rules
_TABLE = frozenset(['colgroup', 'tbody', 'td', 'tfoot', 'th', 'thead', 'tr'])
_CLOSE: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    'li': (frozenset(['li']), frozenset(['ul', 'ol'])),
    'tr': (frozenset(['tr']), frozenset(['table'])),
    'colgroup': (_TABLE, frozenset(['table'])),
    'tbody': (_TABLE, frozenset(['table'])),
    'tfoot': (_TABLE, frozenset(['table'])),
    'thead': (_TABLE, frozenset(['table'])),
    'dd': (frozenset(['dd', 'dt']), frozenset(['dl'])),
    'dt': (frozenset(['dd', 'dt']), frozenset(['dl'])),
    'rp': (frozenset(['rp', 'rt']), frozenset(['dl'])),
    'rt': (frozenset(['rp', 'rt']), frozenset(['dl'])),
    'td': (frozenset(['th', 'td']), frozenset(['table'])),
    'th': (frozenset(['th', 'td']), frozenset(['table'])),
}

# HTML parent elements that signal no more content when closed, but that are also phrasing content
_NO_MORE_CONTENT = {'ruby': ('rt', 'rp'), 'select': ('option', 'optgroup')}

# HTML elements categorized as phrasing content (and obsolete inline elements)
_PHRASING = frozenset(
    ['acronym', 'applet', 'basefont', 'big', 'font', 'strike', 'tt', 'a', 'abbr', 'area', 'audio', 'b', 'bdi', 'bdo',
     'br', 'button', 'canvas', 'cite', 'code', 'data', 'datalist', 'del', 'dfn', 'em', 'embed', 'i', 'iframe', 'img',
     'input', 'ins', 'kbd', 'keygen', 'label', 'link', 'map', 'mark', 'math', 'meta', 'meter', 'noscript', 'object',
     'output', 'picture', 'progress', 'q', 'ruby', 's', 'samp', 'script', 'select', 'slot', 'small', 'span', 'strong',
     'sub', 'sup', 'svg', 'template', 'textarea', 'time', 'u', 'var', 'video', 'wbr']
)  # fmt: skip

# HTML elements that don't get their self-closing flag acknowledged
_BLOCK = frozenset(
    ['a', 'address', 'applet', 'article', 'aside', 'b', 'big', 'blockquote', 'body', 'button', 'caption', 'center',
     'code', 'col', 'colgroup', 'dd', 'details', 'dialog', 'dir', 'div', 'dl', 'dt', 'em', 'fieldset', 'figcaption',
     'figure', 'font', 'footer', 'form', 'frameset', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'head', 'header', 'hgroup',
     'html', 'i', 'iframe', 'li', 'listing', 'main', 'marquee', 'menu', 'nav', 'nobr', 'noembed', 'noframes',
     'noscript', 'object', 'ol', 'optgroup', 'option', 'p', 'plaintext', 'pre', 'rp', 'rt', 's', 'script', 'section',
     'select', 'small', 'strike', 'strong', 'style', 'summary', 'table', 'tbody', 'td', 'template', 'textarea',
     'tfoot', 'th', 'thead', 'title', 'tr', 'tt', 'u', 'ul', 'xmp']
)  # fmt: skip


def parse(text: str, xml: bool) -> RootNode:
    """Parse HTML or XML into a tree of nodes."""
    return _Parser(text, xml).parse()


class _Parser:
    def __init__(self, text: str, xml: bool) -> None:
        self.text = text
        self.xml = xml
        self.pos = 0

    def parse(self) -> RootNode:
        root = RootNode()
        current: ParentNode = root
        text, xml = self.text, self.xml

        while self.pos < len(text):
            before = self.pos

            # Text
            if (match := self._match(_TEXT_RE)) is not None:
                current.insert_text(html.unescape(match.group(0)))
                continue

            # DOCTYPE
            if (match := self._match(_DOCTYPE_RE)) is not None:
                current.append_child(DoctypeNode(match.group(1) if xml else self._first_gt(before, match)))
                continue

            # Comment
            if (match := self._match(_COMMENT_RE)) is not None:
                current.append_child(CommentNode(match.group(1)))
                continue

            # CDATA
            if (match := self._match(_CDATA_RE)) is not None:
                foreign = xml or _foreign(current)
                current.append_child(CDATANode(match.group(1) if foreign else self._first_gt(before, match)))
                continue

            # Processing instruction
            if (match := self._match(_PI_RE)) is not None:
                current.append_child(PINode(match.group(1) if xml else self._first_gt(before, match)))
                continue

            # Tag
            if (start := self._match(_TAG_START_RE)) is not None:
                if (result := self._tag(current, start)) is not None:
                    current = result
                    continue
                self.pos = before

            # Runaway "<"
            if text.startswith('<', self.pos):
                current.insert_text('<')
                self.pos += 1
                continue

            break

        return root

    def _first_gt(self, start: int, match: re.Match[str]) -> str:
        # DOCTYPE, CDATA and processing instructions end at the first ">" in HTML
        value = match.group(1)
        if (index := value.find('>')) < 0:
            return value
        self.pos = start + match.group(0).index('>') + 1
        return value[:index]

    def _match(self, regex: re.Pattern[str]) -> re.Match[str] | None:
        if (match := regex.match(self.text, self.pos)) is not None:
            self.pos = match.end()
        return match

    def _script_content(self) -> tuple[str, bool]:
        """Extract script content, it can contain nested tags inside HTML comments."""
        text = self.text
        start = self.pos
        state = 0
        while self.pos < len(text):
            self._match(_SCRIPT_NO_LT_RE if state == 0 else _SCRIPT_NO_LT_OR_DASH_RE)
            pos = self.pos
            if pos >= len(text):
                break

            # "</script>"
            if state != 2 and self._match(_SCRIPT_CLOSE_RE) is not None:
                return text[start:pos], True

            # "</script" (end of nested script)
            if state == 2 and self._match(_SCRIPT_NESTED_CLOSE_RE) is not None:
                state = 1
                continue

            # "<!--" (only outside HTML comment)
            if state == 0:
                if text.startswith('<!--', pos):
                    self.pos = pos + 4
                    state = 1
                else:
                    self.pos = pos + 1
                continue

            # "-->" (only inside HTML comment)
            if text.startswith('-->', pos):
                self.pos = pos + 3
                state = 0
                continue

            # "<script>" (only inside HTML comment)
            if state == 1 and self._match(_SCRIPT_OPEN_RE) is not None:
                state = 2
                continue

            self.pos = pos + 1

        return text[start:], False

    def _tag(self, current: ParentNode, start: re.Match[str]) -> ParentNode | None:
        xml = self.xml
        tag = start.group(2) if xml else start.group(2).lower()

        # Attributes
        attrs: dict[str, str] = {}
        while self.pos < len(self.text) and (attr := self._match(_TAG_ATTR_RE)) is not None:
            name = attr.group(1) if xml else attr.group(1).lower()
            value = attr.group(2) if attr.group(2) is not None else attr.group(3)
            value = value if value is not None else attr.group(4)
            attrs[name] = html.unescape(value or '')

        # No full tag
        if (end := self._match(_TAG_END_RE)) is None:
            return None
        close = end.group(1) is not None

        # End
        if start.group(1) is not None:
            if not xml and tag in _NO_MORE_CONTENT:
                for no_more_content in _NO_MORE_CONTENT[tag]:
                    current = _end(current, xml, no_more_content)
            return _end(current, xml, tag)

        # Start ("image" is an alias for "img")
        if not xml and tag == 'image':
            tag = 'img'
        current = _start(current, xml, tag, attrs)

        # Element without end tag (self-closing)
        if (not xml and tag in EMPTY) or ((xml or tag not in _BLOCK) and close):
            current = _end(current, xml, tag)

        # Raw text elements (not in foreign content)
        if xml or (tag not in RAW and tag not in RCDATA) or _foreign(current.parent):
            return current

        # "script" (allows nested tags inside HTML comments)
        if tag == 'script':
            content, found_end = self._script_content()
            if content:
                current.append_child(TextNode(content, raw=True))
            return _end(current, xml, tag) if found_end else current

        raw_re = re.compile(rf'(.*?)</{re.escape(tag)}(?=[\s/>])[^>]*>?', re.DOTALL | re.IGNORECASE)
        if (raw := self._match(raw_re)) is None:
            return current
        if tag in RCDATA:
            current.append_child(TextNode(html.unescape(raw.group(1))))
        else:
            current.append_child(TextNode(raw.group(1), raw=True))
        return _end(current, xml, tag)


def _end(current: ParentNode, xml: bool, tag: str) -> ParentNode:
    node = current
    while (parent := node.parent) is not None:
        if isinstance(node, ElementNode):
            # Don't traverse a container tag
            if node.tag in _SCOPE and node.tag != tag:
                break

            # Right tag
            if node.tag == tag:
                return parent

            # Phrasing content can only cross phrasing content
            if not xml and tag in _PHRASING and node.tag not in _PHRASING:
                break
        node = parent
    return current


def _foreign(node: ParentNode | None) -> bool:
    # Search stack for SVG and MathML elements, but stop at HTML integration points
    while isinstance(node, ElementNode):
        if node.tag in _SCOPE:
            return True
        if node.tag in _INTEGRATION:
            return False
        if node.tag == 'annotation-xml' and re.match(
            r'^(?:text/html|application/xhtml\+xml)$', node.attrs.get('encoding', ''), re.IGNORECASE
        ):
            return False
        node = node.parent
    return False


def _start(current: ParentNode, xml: bool, tag: str, attrs: dict[str, str]) -> ParentNode:
    # Autoclose optional HTML elements
    if not xml and isinstance(current, ElementNode):
        if tag in _END:
            current = _end(current, xml, _END[tag])

        # Close allowed parent elements in scope
        elif tag in _CLOSE:
            allowed, scope = _CLOSE[tag]
            parent: ElementNode = current
            while parent.tag not in scope:
                if parent.tag in allowed:
                    current = _end(current, xml, parent.tag)
                if not isinstance(parent.parent, ElementNode):
                    break
                parent = parent.parent

    node = ElementNode(tag, attrs)
    current.append_child(node)
    return node
