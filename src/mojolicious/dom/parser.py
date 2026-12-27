"""Relaxed HTML/XML parser, it handles all kinds of broken markup."""

import html
import re
from html.entities import html5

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

_TEXT_RE = re.compile(r'[^<]+', re.DOTALL)
_DOCTYPE_RE = re.compile(
    r"""<!DOCTYPE\s*(\w+(?:(?:\s+\w+)?(?:\s+(?:"[^"]*"|'[^']*'))+)?(?:\s+\[(?:[^<\]]|<(?!!DOCTYPE)|\](?!\s*>))*+\])?\s*)>""",
    re.DOTALL | re.IGNORECASE,
)
_COMMENT_RE = re.compile(r'<!--(.*?)(?:--!?|(?<=<!--)-?(?=>))>', re.DOTALL)
_CDATA_RE = re.compile(r'<!\[CDATA\[(.*?)\]\]>', re.DOTALL | re.IGNORECASE)
_PI_RE = re.compile(r'<\?(.*?)\?>', re.DOTALL)
# DOCTYPE, CDATA (outside of foreign content) and processing instructions end at the first ">" in HTML
_HTML_DOCTYPE_RE = re.compile(r'<!DOCTYPE\s*+([^>]*)>', re.IGNORECASE)
_HTML_CDATA_RE = re.compile(r'<!\[CDATA\[([^>]*?)(?:\]\])?>', re.IGNORECASE)
_HTML_PI_RE = re.compile(r'<\?([^>]*?)\??>')
_TAG_ATTR_RE = re.compile(r"""([^<>=\s/0-9.\-][^<>=\s/]*|/)(?:\s*=\s*(?:(["'])(.*?)\2|([^>\s]*)))?\s*""", re.DOTALL)
_TAG_START_RE = re.compile(r'<(?:(/)\s*)?([^<>\s/0-9.\-][^<>\s/]*)\s*(?:=\s*)?')
_MARKUP: dict[str, tuple[type[CDATANode | CommentNode | DoctypeNode | PINode], re.Pattern[str]]] = {
    'cdata': (CDATANode, _CDATA_RE),
    'comment': (CommentNode, _COMMENT_RE),
    'doctype': (DoctypeNode, _DOCTYPE_RE),
    'pi': (PINode, _PI_RE),
    'html_cdata': (CDATANode, _HTML_CDATA_RE),
    'html_doctype': (DoctypeNode, _HTML_DOCTYPE_RE),
    'html_pi': (PINode, _HTML_PI_RE),
}
_ATTR_REF_RE = re.compile(r'&(#[0-9]+;?|#[xX][0-9a-fA-F]+;?|[^\t\n\f <&#;]{1,32};?)')

_SCRIPT_NO_LT_RE = re.compile(r'[^<]*', re.DOTALL)
_SCRIPT_NO_LT_OR_DASH_RE = re.compile(r'[^<\-]*', re.DOTALL)
_SCRIPT_CLOSE_RE = re.compile(r'</script(?=[\s/>])[^>]*>?', re.DOTALL | re.IGNORECASE)
_SCRIPT_NESTED_CLOSE_RE = re.compile(r'</script(?=[\s/>])', re.DOTALL | re.IGNORECASE)
_SCRIPT_OPEN_RE = re.compile(r'<script(?=[\s/>])', re.DOTALL | re.IGNORECASE)

# HTML elements that only contain raw text
RAW = frozenset(['iframe', 'noembed', 'noframes', 'script', 'style', 'xmp'])

# HTML elements with raw text that is not human-readable
CODE = frozenset(['script', 'style'])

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
    'li': (frozenset(['li']), frozenset(['ul', 'ol']) | _SCOPE),
    'tr': (frozenset(['tr']), frozenset(['table']) | _SCOPE),
    'colgroup': (_TABLE, frozenset(['table']) | _SCOPE),
    'tbody': (_TABLE, frozenset(['table']) | _SCOPE),
    'tfoot': (_TABLE, frozenset(['table']) | _SCOPE),
    'thead': (_TABLE, frozenset(['table']) | _SCOPE),
    'dd': (frozenset(['dd', 'dt']), frozenset(['dl']) | _SCOPE),
    'dt': (frozenset(['dd', 'dt']), frozenset(['dl']) | _SCOPE),
    'rp': (frozenset(['rp', 'rt']), frozenset(['ruby']) | _SCOPE),
    'rt': (frozenset(['rp', 'rt']), frozenset(['ruby']) | _SCOPE),
    'td': (frozenset(['th', 'td']), frozenset(['table']) | _SCOPE),
    'th': (frozenset(['th', 'td']), frozenset(['table']) | _SCOPE),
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

# Deeper elements are added as siblings, like in browsers (Chromium uses 512 too), this keeps every walk up the tree
# short, so deeply nested markup cannot make parsing quadratic
_MAX_DEPTH = 512


def parse(text: str, xml: bool) -> RootNode:
    """Parse HTML or XML into a tree of nodes."""
    return _Parser(text, xml).parse()


class _Parser:
    def __init__(self, text: str, xml: bool) -> None:
        self.text = text
        self.xml = xml
        self.pos = 0
        self.unclosed: set[str] = set()
        # Offsets of attributes that have already been tried for "<" characters in the attributes of incomplete tags
        self._incomplete = 0
        self._tried: set[int] = set()
        # Depth of elements by id, the nodes stay alive in the tree while parsing
        self._depths: dict[int, int] = {}
        # Text is collected and added at once, merging pieces one by one into a text node would be quadratic
        self._text: list[str] = []

    def parse(self) -> RootNode:
        root = RootNode()
        current: ParentNode = root
        self._depths[id(root)] = 0
        text, xml = self.text, self.xml

        while self.pos < len(text):
            before = self.pos

            # Text
            if (match := self._match(_TEXT_RE)) is not None:
                self._text.append(html.unescape(match.group(0)))
                continue

            # DOCTYPE, comment, CDATA and processing instruction
            if (kind := _markup_kind(text, before)) is not None:
                if not xml and kind != 'comment' and not (kind == 'cdata' and _foreign(current)):
                    kind = f'html_{kind}'
                if kind not in self.unclosed:
                    node_type, regex = _MARKUP[kind]
                    if (match := self._match(regex)) is not None:
                        self._flush_text(current)
                        current.append_child(node_type(match.group(1)))
                        continue

                    # Without an end for this one, there is none for later ones either (DOCTYPE can fail for other
                    # reasons in XML)
                    if kind != 'doctype':
                        self.unclosed.add(kind)

            # Tag
            if (start := self._match(_TAG_START_RE)) is not None:
                if (result := self._tag(current, start)) is not None:
                    current = result
                    continue
                self.pos = before

            # Runaway "<"
            if text.startswith('<', self.pos):
                self._text.append('<')
                self.pos += 1
                continue

            break

        self._flush_text(current)
        return root

    def _flush_text(self, current: ParentNode) -> None:
        if self._text:
            current.insert_text(''.join(self._text))
            self._text.clear()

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
        attrs: dict[str, str | None] = {}
        close = False
        retry = start.start() < self._incomplete
        while True:
            # Attributes of incomplete tags only have to be parsed once more, or many "<" characters would be quadratic
            if retry:
                if self.pos in self._tried:
                    break
                self._tried.add(self.pos)
            if (attr := self._match(_TAG_ATTR_RE)) is None:
                break
            name = attr.group(1) if xml else attr.group(1).lower()
            if name == '/':
                close = True
            else:
                value = attr.group(3) if attr.group(3) is not None else attr.group(4)
                attrs[name] = None if value is None else _unescape_attr(value)

        # No full tag
        if not self.text.startswith('>', self.pos):
            self._incomplete = max(self._incomplete, self.pos)
            return None
        self.pos += 1
        self._flush_text(current)

        # End
        if start.group(1) is not None:
            if not xml and tag in _NO_MORE_CONTENT:
                for no_more_content in _NO_MORE_CONTENT[tag]:
                    current = _end(current, xml, no_more_content)
            return _end(current, xml, tag)

        # Start ("image" is an alias for "img")
        if not xml and tag == 'image':
            tag = 'img'
        if self._depths[id(current)] >= _MAX_DEPTH and (parent := current.parent) is not None:
            current = parent
        current = _start(current, xml, tag, attrs)
        self._depths[id(current)] = self._depths[id(current.parent)] + 1

        # Element without end tag (self-closing)
        if (not xml and tag in EMPTY) or ((xml or tag not in _BLOCK) and close):
            current = _end(current, xml, tag)

        # Raw text elements (not in foreign content, and without an end tag for an element, there is none for later
        # elements of the same type either)
        if xml or (tag not in RAW and tag not in RCDATA) or tag in self.unclosed or _foreign(current.parent):
            return current

        # "script" (allows nested tags inside HTML comments)
        if tag == 'script':
            content, found_end = self._script_content()
            if content:
                current.append_child(TextNode(content, raw=True))
            return _end(current, xml, tag) if found_end else current

        raw_re = re.compile(rf'(.*?)</{re.escape(tag)}(?=[\s/>])[^>]*>?', re.DOTALL | re.IGNORECASE)
        if (raw := self._match(raw_re)) is None:
            self.unclosed.add(tag)
            return current
        if tag in RCDATA:
            current.append_child(TextNode(html.unescape(raw.group(1))))
        else:
            current.append_child(TextNode(raw.group(1), raw=True))
        return _end(current, xml, tag)


def _markup_kind(text: str, pos: int) -> str | None:
    # Only trying the regex for the opener keeps failures fast
    opener = text[pos : pos + 9].upper()
    if opener.startswith('<!--'):
        return 'comment'
    if opener == '<!DOCTYPE':
        return 'doctype'
    if opener == '<![CDATA[':
        return 'cdata'
    return 'pi' if opener.startswith('<?') else None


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


def _attr_ref(match: re.Match[str]) -> str:
    # Legacy named references without ";" are not decoded if followed by an alphanumeric character or "="
    name = match.group(1)
    if name.startswith('#'):
        return html.unescape(match.group(0))
    if name in html5:
        return html5[name]
    for end in range(len(name) - 1, 1, -1):
        if name[:end] in html5:
            return match.group(0) if name[end].isalnum() or name[end] == '=' else html5[name[:end]] + name[end:]
    return match.group(0)


def _unescape_attr(value: str) -> str:
    return _ATTR_REF_RE.sub(_attr_ref, value)


def _foreign(node: ParentNode | None) -> bool:
    # Search stack for SVG and MathML elements, but stop at HTML integration points
    while isinstance(node, ElementNode):
        if node.tag in _SCOPE:
            return True
        if node.tag in _INTEGRATION:
            return False
        if node.tag == 'annotation-xml' and re.match(
            r'^(?:text/html|application/xhtml\+xml)$', node.attrs.get('encoding') or '', re.IGNORECASE
        ):
            return False
        node = node.parent
    return False


def _start(current: ParentNode, xml: bool, tag: str, attrs: dict[str, str | None]) -> ParentNode:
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
