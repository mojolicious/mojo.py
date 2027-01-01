"""HTML/XML DOM parser and CSS selectors."""

import re
import time

import pytest

from mojolicious import Markup
from mojolicious.dom import DOM


class TestParser:
    def test_html_fragment(self):
        dom = DOM('<p class="foo">Mojo</p><!-- Test -->')
        assert str(dom) == '<p class="foo">Mojo</p><!-- Test -->'
        assert dom.at('p').attr == {'class': 'foo'}
        assert dom.at('p').text() == 'Mojo'

    def test_xml_document(self):
        dom = DOM('<link>http://mojolicious.org<?just a test?><![CDATA[another test]]></link>', xml=True)
        assert dom.at('link').text() == 'http://mojolicious.organother test'
        assert str(dom) == '<link>http://mojolicious.org<?just a test?><![CDATA[another test]]></link>'

    def test_xml_detection(self):
        dom = DOM('<?xml version="1.0"?><Foo><Bar baz="" /></Foo>')
        assert dom.xml is True
        assert dom.at('Bar').tag == 'Bar'
        assert dom.at('bar') is None
        assert str(dom.at('Bar')) == '<Bar baz="" />'
        assert DOM('<Foo />').at('foo') is not None

    def test_entities(self):
        dom = DOM('<p class="&lt;foo&gt;">&lt;bar&gt; &amp; &hearts; &#9829;</p>')
        assert dom.at('p').attr['class'] == '<foo>'
        assert dom.at('p').text() == '<bar> & ♥ ♥'
        assert str(dom) == '<p class="&lt;foo&gt;">&lt;bar&gt; &amp; ♥ ♥</p>'

    def test_attributes(self):
        dom = DOM('<div id=a data-foo="bar" class=\'x y\' disabled>Test</div>')
        assert dom.at('div').attr == {'id': 'a', 'data-foo': 'bar', 'class': 'x y', 'disabled': None}
        assert str(dom) == '<div id="a" data-foo="bar" class="x y" disabled>Test</div>'

    def test_uppercase_and_whitespace(self):
        dom = DOM('<DIV  ID = "a"\n>Test</DIV >')
        assert dom.at('div#a').text() == 'Test'

    def test_optional_li_tags(self):
        dom = DOM("""
    <ul>
      <li>
        <ol>
          <li>F
          <li>G
        </ol>
      <li>A</li>
      <LI>B
      <li>C</li>
      <li>D
      <li>E
    </ul>""")
        assert dom.find('ul > li > ol > li')[0].text() == 'F\n          '
        assert dom.find('ul > li > ol > li')[1].text() == 'G\n        '
        assert dom.find('ul > li')[1].text() == 'A'
        assert dom.find('ul > li')[2].text() == 'B\n      '
        assert dom.find('ul > li')[5].text() == 'E\n    '

    def test_optional_p_and_table_tags(self):
        dom = DOM('<div><p>One<p>Two<div>Three</div></div>')
        assert [p.text() for p in dom.find('p')] == ['One', 'Two']
        dom = DOM('<table><tr><td>A<td>B<tr><td>C</table>')
        assert [td.text() for td in dom.find('tr:first-child > td')] == ['A', 'B']
        assert dom.at('tr:last-child > td').text() == 'C'

    def test_runaway_lt(self):
        dom = DOM('<td><div class="test">works</div> 75% and < 85% test<br /></td>')
        assert dom.at('.test').text() == 'works'
        assert '< 85%' in dom.at('td').text()

    def test_script_and_style(self):
        dom = DOM('<script>if (a < b && c > d) { x = "<p>"; }</script><style>p > a { }</style>')
        assert dom.at('script').text() == 'if (a < b && c > d) { x = "<p>"; }'
        assert str(dom) == '<script>if (a < b && c > d) { x = "<p>"; }</script><style>p > a { }</style>'
        assert DOM('<script> console.log("<!-- <script> </script> -->"); </script>').at('script').text() == (
            ' console.log("<!-- <script> </script> -->"); '
        )

    def test_title_and_textarea(self):
        dom = DOM('<title>&lt;b&gt;</title><textarea><p>x &amp; y</p></textarea>')
        assert dom.at('title').text() == '<b>'
        assert dom.at('textarea').text() == '<p>x & y</p>'

    def test_comments(self):
        dom = DOM('<!--> <p>a</p> <!---> <p>b</p> <!-- c --!>')
        assert [p.text() for p in dom.find('p')] == ['a', 'b']


class TestSelectors:
    html = """
<div id="container">
  <p class="intro first">One</p>
  <p class="intro">Two <a href="/three">Three</a></p>
  <ul><li>A</li><li>B</li><li>C</li><li>D</li></ul>
  <input type="checkbox" name="x" checked>
  <span lang="en-US">Hello</span>
</div>
"""

    def test_basic(self):
        dom = DOM(self.html)
        assert dom.at('#container p').text() == 'One'
        assert [p.text() for p in dom.find('p.intro')] == ['One', 'Two ']
        assert dom.at('p.intro.first').text() == 'One'
        assert dom.at('a[href]').text() == 'Three'
        assert dom.at('a[href="/three"]').text() == 'Three'
        assert dom.at('a[href^="/th"]').text() == 'Three'
        assert dom.at('a[href$=ree]').text() == 'Three'
        assert dom.at('a[href*="hr"]').text() == 'Three'
        assert dom.at('span[lang|=en]').text() == 'Hello'
        assert dom.at('a[href="/THREE" i]').text() == 'Three'
        assert dom.at('a[href="/THREE"]') is None
        assert dom.at('div, a').tag == 'div'

    def test_combinators(self):
        dom = DOM(self.html)
        assert dom.at('div > p > a').text() == 'Three'
        assert dom.at('p + p').text() == 'Two '
        assert dom.at('p ~ ul > li').text() == 'A'
        assert dom.at('div > a') is None

    def test_pseudo_classes(self):
        dom = DOM(self.html)
        assert dom.at('li:first-child').text() == 'A'
        assert dom.at('li:last-child').text() == 'D'
        assert [li.text() for li in dom.find('li:nth-child(odd)')] == ['A', 'C']
        assert [li.text() for li in dom.find('li:nth-child(even)')] == ['B', 'D']
        assert [li.text() for li in dom.find('li:nth-child(n+3)')] == ['C', 'D']
        assert [li.text() for li in dom.find('li:nth-last-child(-n+2)')] == ['C', 'D']
        assert [li.text() for li in dom.find('li:not(:first-child)')] == ['B', 'C', 'D']
        assert dom.at('p:first-of-type').text() == 'One'
        assert dom.at(':checked').attr['name'] == 'x'
        assert dom.at('a:link').text() == 'Three'
        assert dom.at('p:has(a)').text() == 'Two '
        assert dom.at('ul:has(> li)').tag == 'ul'
        assert dom.at('p:is(.first)').text() == 'One'
        assert dom.at('p:text(two)').text() == 'Two '
        assert dom.at('p:text(/^O/)').text() == 'One'
        assert dom.at(':root').tag == 'div'
        assert dom.at('ul:empty') is None
        assert DOM('<p></p><p>x</p>').at('p:empty') is not None

    def test_scoped(self):
        dom = DOM("""
<p>Zero</p>
<div>
  <p>One</p>
  <p>Two</p>
  <p><a href="#">Link</a></p>
</div>
<div>
  <p>Three</p>
  <p>Four</p>
  <i>Six</i>
</div>
<p>Five</p>
""")
        assert dom.at('div p').at(':scope').text() == 'One'
        assert dom.at('div').at(':scope > p').text() == 'One'
        assert dom.at('div').at('> p').text() == 'One'
        assert dom.at('div p').at('+ p').text() == 'Two'
        assert dom.at('div p').at('~ p a').text() == 'Link'
        assert dom.at('div').at(':scope > a') is None
        assert dom.find('div')[1].at('> p').text() == 'Three'
        assert dom.at('div').at('p:not(:scope > *)').text() == 'Zero'
        assert dom.at('div').at('div p, ~ p').text() == 'Five'
        assert dom.at('> p').text() == 'Zero'
        assert dom.at('p:has(+ i)').text() == 'Four'
        assert dom.at('p:has(:scope ~ i)').text() == 'Three'
        assert dom.find('div:not(:has(i)) > p')[-1].text(recursive=True) == 'Link'
        assert dom.at('div p').matches(':scope') is False
        # The root has no siblings
        assert dom.find(':scope + p') == []
        assert dom.find(':scope ~ p') == []
        assert dom.find('p:is(:scope + p)') == []
        assert dom.at('p').matches(':scope ~ :scope > p') is False

    def test_unicode_and_escaped(self):
        dom = DOM('<html><div id="☃x">Snowman</div><div class="x ♥">Heart</div></html>')
        assert dom.at('#\\\n\\002603x').text() == 'Snowman'
        assert dom.at('#\\2603 x').text() == 'Snowman'
        assert dom.at('[id="\\2603 x"]').text() == 'Snowman'
        assert dom.at('html #☃x').text() == 'Snowman'
        assert dom.at('div[id^=☃]').text() == 'Snowman'
        assert dom.at('.\\2665').text() == 'Heart'
        assert dom.at('html .♥').text() == 'Heart'
        assert dom.at('[class~=x]').text() == 'Heart'

    def test_namespaces(self):
        dom = DOM(
            '<?xml version="1.0"?><bk:book xmlns="uri:default" xmlns:bk="uri:book">'
            '<bk:title>Mojo</bk:title><isbn>123</isbn></bk:book>'
        )
        assert dom.at('book title').text() == 'Mojo'
        assert dom.at('bk|title', {'bk': 'uri:book'}).text() == 'Mojo'
        assert dom.at('bk|isbn', {'bk': 'uri:book'}) is None
        assert dom.at('d|isbn', {'d': 'uri:default'}).text() == '123'
        assert dom.at('title').namespace() == 'uri:book'
        assert dom.at('isbn').namespace() == 'uri:default'
        assert dom.at('|isbn') is None


class TestNavigation:
    def test_traversal(self):
        dom = DOM('<div><p id="a">A</p><b>B</b><p id="c">C</p></div>')
        b = dom.at('b')
        assert b.parent().tag == 'div'
        assert b.next().attr['id'] == 'c'
        assert b.previous().attr['id'] == 'a'
        assert [el.tag for el in b.ancestors()] == ['div']
        assert [el.attr['id'] for el in b.preceding()] == ['a']
        assert [el.attr['id'] for el in b.following('p')] == ['c']
        assert [el.tag for el in dom.at('div').children()] == ['p', 'b', 'p']
        assert [el.tag for el in dom.at('div').children('p')] == ['p', 'p']
        assert dom.at('#c').next() is None
        assert b.root().tag is None
        assert dom.at('#c').selector() == 'div:nth-child(1) > p:nth-child(3)'
        assert dom.at('div').content() == '<p id="a">A</p><b>B</b><p id="c">C</p>'

    def test_text(self):
        dom = DOM('<div>Hello <b>World</b>!<script>x</script></div>')
        assert dom.at('div').text() == 'Hello !'
        assert dom.at('div').text(recursive=True) == 'Hello World!'

    def test_form_values(self):
        dom = DOM("""
<form>
  <input name="a" value="A">
  <input type="checkbox" name="b">
  <input type="radio" name="c" value="C">
  <textarea name="d">D</textarea>
  <select name="e"><option>E1</option><option selected>E2</option></select>
  <select name="f" multiple><option value="F1" selected>x</option><option selected>F2</option></select>
  <select name="g" multiple><option>G</option></select>
  <button name="h" value="H">Ok</button>
</form>""")
        assert dom.at('[name=a]').val() == 'A'
        assert dom.at('[name=b]').val() == 'on'
        assert dom.at('[name=c]').val() == 'C'
        assert dom.at('[name=d]').val() == 'D'
        assert dom.at('[name=e]').val() == 'E2'
        assert dom.at('[name=f]').val() == ['F1', 'F2']
        assert dom.at('[name=g]').val() is None
        assert dom.at('[name=h]').val() == 'H'


class TestManipulation:
    def test_add_and_remove(self):
        dom = DOM('<ul><li>A</li><li>B</li></ul>')
        dom.at('li').append('<li>A2</li>').prepend('<li>Z</li>')
        assert str(dom) == '<ul><li>Z</li><li>A</li><li>A2</li><li>B</li></ul>'
        dom.at('ul').append_content('<li>C</li>').prepend_content('<li>Y</li>')
        assert [li.text() for li in dom.find('li')] == ['Y', 'Z', 'A', 'A2', 'B', 'C']
        for li in dom.find('li:not(:first-child)'):
            li.remove()
        assert str(dom) == '<ul><li>Y</li></ul>'
        dom.at('li').replace('<li>X</li>')
        dom.at('ul').replace_content('<li>W</li>')
        assert str(dom) == '<ul><li>W</li></ul>'
        dom.at('li').tag = 'p'
        dom.at('p').attr['class'] = 'new'
        assert str(dom) == '<ul><p class="new">W</p></ul>'

    def test_wrap(self):
        dom = DOM('<a>Test</a>', xml=True)
        dom.at('a').wrap('<b></b>')
        assert str(dom) == '<b><a>Test</a></b>'
        dom.at('a').wrap('C<c><d>D</d><e>E</e></c>F')
        assert str(dom) == '<b>C<c><d>D<a>Test</a></d><e>E</e></c>F</b>'
        dom.at('b').wrap(DOM.new_tag('i'))
        assert str(dom) == '<i><b>C<c><d>D<a>Test</a></d><e>E</e></c>F</b></i>'
        dom = DOM('<p>Test</p>')
        dom.at('p').wrap_content('<b></b>')
        assert str(dom) == '<p><b>Test</b></p>'

    def test_strip_and_raw_text(self):
        dom = DOM('<div><b>Hello</b> World</div>')
        dom.at('b').strip()
        assert str(dom) == '<div>Hello World</div>'
        dom = DOM('<p><style><img src=x onerror=alert(1)></style></p>')
        for element in dom.find(':not(p)'):
            element.strip()
        assert str(dom) == '<p>&lt;img src=x onerror=alert(1)&gt;</p>'
        dom = DOM('<p></p>')
        dom.at('p').append_content(DOM.new_tag('div', Markup('<b>test</b>')))
        assert str(dom) == '<p><div><b>test</b></div></p>'

    def test_new_tag(self):
        assert str(DOM.new_tag('div')) == '<div></div>'
        assert str(DOM.new_tag('br')) == '<br>'
        assert str(DOM.new_tag('div', '<Hello>', class_='x', data={'id': 23})) == (
            '<div class="x" data-id="23">&lt;Hello&gt;</div>'
        )
        assert str(DOM.new_tag('input', type='checkbox', checked=True, disabled=False, aria_label='Yes')) == (
            '<input type="checkbox" checked aria-label="Yes">'
        )
        # Names cannot be escaped, so invalid ones are rejected
        for name, attrs in [
            ('div', {'data': {'a"><img src=x onerror=alert(1)>': 1}}),
            ('div', {'on x': 1}),
            ('div', {'a=b': 1}),
            ('div onclick=x', {}),
            ('', {}),
        ]:
            with pytest.raises(ValueError, match='Invalid tag or attribute name'):
                DOM.new_tag(name, **attrs)


class TestParserSecurity:
    def test_linear_text(self):
        # Merging text one piece at a time used to be quadratic, this took more than 10 seconds
        started = time.perf_counter()
        dom = DOM('<p>' + 'a<' * 500_000)
        assert time.perf_counter() - started < 3
        assert dom.at('p').text() == 'a<' * 500_000

    def test_linear_siblings(self):
        # Collecting siblings again for every element used to be quadratic, this took more than 30 seconds
        dom = DOM('<div>' + '<p>x</p>' * 10_000 + '</div>')
        started = time.perf_counter()
        assert len(dom.find('p + p')) == 9_999
        assert len(dom.find('p ~ p')) == 9_999
        assert len(dom.find('p:nth-child(2n+1)')) == 5_000
        assert len(dom.find('p:last-of-type')) == 1
        assert len(dom.find('div > p:only-child')) == 0
        assert time.perf_counter() - started < 3

    def test_image_alias(self):
        dom = DOM('<image src="foo.png">test')
        assert dom.at('img').attr['src'] == 'foo.png'
        assert str(dom) == '<img src="foo.png">test'

    def test_markup_declarations_end_at_first_gt(self):
        dom = DOM('<![CDATA[><img src=x onerror=alert(1)>]]>')
        assert dom.at('img').attr['onerror'] == 'alert(1)'
        for img in dom.find('img'):
            img.remove()
        assert str(dom) == '<![CDATA[]]>]]&gt;'
        dom = DOM('<?><img src=x onerror=alert(1)>?>')
        assert dom.at('img').attr['onerror'] == 'alert(1)'
        for img in dom.find('img'):
            img.remove()
        assert str(dom) == '<??>?&gt;'
        dom = DOM('<!DOCTYPE html [><img src=x onerror=alert(1)>]>')
        for img in dom.find('img'):
            img.remove()
        assert str(dom) == '<!DOCTYPE html [>]&gt;'
        assert str(DOM('<p><![CDATA[1 < 2]]><?php echo 1?></p>')) == '<p><![CDATA[1 < 2]]><?php echo 1?></p>'
        dom = DOM('<svg><script><![CDATA[ if (a > b) {} ]]></script></svg>')
        assert str(dom) == '<svg><script><![CDATA[ if (a > b) {} ]]></script></svg>'
        dom = DOM('<svg><foreignObject><![CDATA[><img src=x onerror=alert(1)>]]></foreignObject></svg>')
        assert dom.at('foreignobject img').attr['onerror'] == 'alert(1)'
        dom = DOM('<root><![CDATA[><img src=x onerror=alert(1)>]]></root>', xml=True)
        assert dom.at('img') is None
        assert dom.at('root').text() == '><img src=x onerror=alert(1)>'

    def test_raw_text_in_foreign_content(self):
        dom = DOM('<svg><style><img src=x onerror=alert(1)></style></svg>')
        assert dom.at('svg > style > img').attr['onerror'] == 'alert(1)'
        assert DOM('<math><script><img src=x onerror=alert(1)></script></math>').at('math > script > img')
        assert DOM('<svg><title><img src=x onerror=alert(1)></title></svg>').at('svg > title > img')
        dom = DOM('<svg><foreignObject><style><b>test</b></style></foreignObject></svg>')
        assert dom.at('b') is None
        assert dom.at('style').text() == '<b>test</b>'
        assert DOM('<math><mi><style><b>test</b></style></mi></math>').at('b') is None
        assert DOM('<math><annotation-xml><style><b>test</b></style></annotation-xml></math>').at('b') is not None
        html = '<math><annotation-xml encoding="text/html"><style><b>test</b></style></annotation-xml></math>'
        assert DOM(html).at('b') is None

    @pytest.mark.parametrize('tag', ['iframe', 'noembed', 'noframes', 'xmp'])
    def test_obsolete_raw_text_elements(self, tag):
        html = f'<{tag}><b>1</b> & <!-- 2 </{tag}><i>3</i>'
        dom = DOM(html)
        assert dom.at('b') is None
        assert dom.at(tag).text() == '<b>1</b> & <!-- 2 '
        assert dom.text(recursive=True) == '<b>1</b> & <!-- 2 3'
        assert str(dom) == html
        dom.at(tag).strip()
        assert str(dom) == '&lt;b&gt;1&lt;/b&gt; &amp; &lt;!-- 2 <i>3</i>'
        assert DOM(f'<{tag}><b>1</b></{tag}>', xml=True).at('b').text() == '1'

    def test_raw_text_end_tags(self):
        dom = DOM('<style></style/><img src=x onerror=alert(1)></style>')
        assert dom.at('style').text() == ''
        assert dom.at('img').attr['onerror'] == 'alert(1)'
        dom = DOM('<script>1</script/><img src=x onerror=alert(1)></script>')
        assert dom.at('script').text() == '1'
        assert str(DOM('<style>a</style foo="bar">b')) == '<style>a</style>b'
        assert str(DOM('<title>a</title/>b')) == '<title>a</title>b'
        assert str(DOM('<div><p>a</p/>b</div>')) == '<div><p>a</p>b</div>'
        assert str(DOM('<textarea>unclosed')) == '<textarea>unclosed</textarea>'
        assert DOM('<script>a<!--b').at('script').text() == 'a<!--b'

    def test_scopes(self):
        assert str(DOM('<p><svg><div /></svg>')) == '<p><svg><div></div></svg></p>'
        assert str(DOM('<p><math><div /></math>')) == '<p><math><div></div></math></p>'
        assert str(DOM('<p><svg></p>')) == '<p><svg></svg></p>'
        assert str(DOM('<b><div>a</b></div>')) == '<b><div>a</div></b>'

    def test_optional_tags(self):
        dom = DOM("""
    <table>
      <col id=morefail>
      <col id=fail>
      <colgroup>
        <col id=foo>
        <col class=foo>
      <colgroup>
        <col id=bar>
    </table>""")
        assert [col.attr['id'] for col in dom.find('table > col')] == ['morefail', 'fail']
        assert dom.find('table > colgroup > col')[1].attr['class'] == 'foo'
        assert dom.find('table > colgroup > col')[2].attr['id'] == 'bar'
        dom = DOM('<ul><li>A<ul><li>B</ul><li>C</ul>')
        assert [li.text() for li in dom.find('ul > li')] == ['A', 'B', 'C']
        dom = DOM('<select><option>A<optgroup label=x><option>B</select>')
        assert str(dom) == '<select><option>A<optgroup label="x"></optgroup></option><option>B</option></select>'
        dom = DOM('<html><head><title>Test</title></head><body><table><tr><td><font>test</td></font></tr></tr>')
        assert dom.at('html body table tr td > font').text() == 'test'


class TestSelectorEdgeCases:
    def test_equations(self):
        dom = DOM('<ul><li>1</li><li>2</li><li>3</li><li>4</li><li>5</li></ul>')
        assert [li.text() for li in dom.find('li:nth-child(+3)')] == ['3']
        assert [li.text() for li in dom.find('li:nth-child(-n+2)')] == ['1', '2']
        assert [li.text() for li in dom.find('li:nth-child(2n - 1)')] == ['1', '3', '5']
        assert dom.find('li:nth-child(foo)') == []
        assert dom.find('li:nth-child()') == []
        assert dom.find('li:unknown-pseudo-class') == []
        assert [li.text() for li in dom.find('li:nth-last-of-type(2)')] == ['4']

    def test_misc(self):
        dom = DOM('<div><a>A</a><b>B</b><i>I</i></div><p>only</p>')
        assert dom.at('b').matches('a + b')
        assert dom.at('i').matches('a ~ i')
        assert not dom.at('a').matches('b + a')
        assert dom.at('p:only-child') is None
        assert dom.at('p:only-of-type').text() == 'only'
        assert dom.at('|p').text() == 'only'
        assert dom.at('x|p', {'y': 'z'}) is None
        assert dom.at('[missing]') is None
        with pytest.raises(ValueError, match='Unknown CSS selector'):
            dom.at('p[')

    def test_navigation_edge_cases(self):
        dom = DOM('<p>Text</p>')
        assert repr(dom) == '<DOM root>'
        assert repr(dom.at('p')) == '<DOM p>'
        assert Markup.escape(dom.at('p')) == '<p>Text</p>'
        assert dom.parent() is None
        assert dom.at('p').next() is None
        assert dom.at('p').previous() is None
        assert dom.selector() is None
        assert dom.namespace() is None
        assert dom.tag is None
        assert dom.matches('p') is False
        dom.tag = 'div'
        assert str(dom) == '<p>Text</p>'
        assert dom.val() is None

    def test_manipulation_edge_cases(self):
        dom = DOM('<p>Text</p>')
        dom.append('<b>sibling of root is ignored</b>')
        dom.strip()
        dom.wrap('<div></div>')
        dom.at('p').wrap('just text')
        dom.at('p').wrap_content('just text')
        assert str(dom) == '<p>Text</p>'
        clone = DOM('<i>Clone</i>').at('i')
        assert clone is not None
        dom.at('p').append(clone)
        dom.at('p').append_content(DOM('<b>Root</b>'))
        assert str(dom) == '<p>Text<b>Root</b></p><i>Clone</i>'
        removed = dom.at('i')
        removed.remove()
        assert removed.matches('i:only-child')
        comment = DOM('<p><!-- a --><![CDATA[b]]></p>').at('p')
        comment.append(DOM('<!-- c -->'))
        assert str(comment.root()) == '<p><!-- a --><![CDATA[b]]></p><!-- c -->'


class TestDOMNodes:
    def test_node_api(self):
        from mojolicious.dom import DOM

        dom = DOM('<!DOCTYPE html><p>Hello <b>World</b><!-- c --><![CDATA[x]]><?pi?></p>')
        assert dom.type == 'root'
        assert [node.type for node in dom.child_nodes()] == ['doctype', 'tag']
        p = dom.at('p')
        assert [node.type for node in p.child_nodes()] == ['text', 'tag', 'comment', 'cdata', 'pi']
        assert [node.type for node in dom.descendant_nodes()] == [
            'doctype', 'tag', 'text', 'tag', 'text', 'comment', 'cdata', 'pi'
        ]  # fmt: skip
        text = p.child_nodes()[0]
        assert text.content() == 'Hello '
        assert repr(text) == '<DOM text>'
        assert text.next_node().tag == 'b'
        assert text.previous_node() is None
        assert [node.type for node in text.following_nodes()] == ['tag', 'comment', 'cdata', 'pi']
        assert p.at('b').previous_node().content() == 'Hello '
        assert [node.type for node in p.at('b').preceding_nodes()] == ['text']
        assert dom.following_nodes() == [] and dom.preceding_nodes() == []
        assert text.at('b') is None and text.find('b') == [] and text.children() == []
        text.append_content('there ').prepend_content('Oh, ')
        comment = text.next_node().next_node()
        comment.replace_content(' replaced ')
        assert str(dom) == '<!DOCTYPE html><p>Oh, Hello there <b>World</b><!-- replaced --><![CDATA[x]]><?pi?></p>'
        text.strip()
        text.wrap_content('<i></i>')
        assert p.at('b').text() == 'World'


# Ported from the Mojo::DOM test suite


def texts(elements):
    return [element.text() for element in elements]


def test_empty():
    assert str(DOM()) == ''
    assert str(DOM('')) == ''
    assert DOM().at('p') is None
    assert str(DOM().append_content('')) == ''
    assert DOM().text(recursive=True) == ''


def test_simple_basics():
    dom = DOM('<div><div FOO="0" id="a">A</div><div id="b">B</div></div>')
    assert dom.at('#b').text() == 'B'
    assert texts(dom.find('div[id]')) == ['A', 'B']
    assert [div.attr['id'] for div in dom.find('[id]')] == ['a', 'b']
    assert dom.at('#a').attr['foo'] == '0'
    assert str(dom) == '<div><div foo="0" id="a">A</div><div id="b">B</div></div>'
    dom.at('#b').remove()
    assert str(dom) == '<div><div foo="0" id="a">A</div></div>'


def test_build_tree_from_scratch():
    assert DOM().append_content('<p>').at('p').append_content('0').text() == '0'


def test_simple_nesting_with_healing():
    dom = DOM('<foo><bar a="b&lt;c">ju<baz a23>s<bazz />t</bar>works</foo>\n')
    assert dom.type == 'root'
    foo = dom.child_nodes()[0]
    assert (foo.type, foo.tag, foo.attr) == ('tag', 'foo', {})
    bar = foo.child_nodes()[0]
    assert (bar.type, bar.tag, bar.attr) == ('tag', 'bar', {'a': 'b<c'})
    assert bar.parent().tag == 'foo'
    assert [(node.type, node.tag or node.content()) for node in bar.child_nodes()] == [('text', 'ju'), ('tag', 'baz')]
    baz = bar.child_nodes()[1]
    assert baz.attr == {'a23': None}
    assert [(node.type, node.tag or node.content()) for node in baz.child_nodes()] == [
        ('text', 's'), ('tag', 'bazz'), ('text', 't')
    ]  # fmt: skip
    assert baz.at('bazz').parent().tag == 'baz'
    assert foo.child_nodes()[1].content() == 'works'
    assert str(dom) == '<foo><bar a="b&lt;c">ju<baz a23>s<bazz></bazz>t</baz></bar>works</foo>\n'


def test_select_based_on_parent():
    dom = DOM("""
  <body>
    <div>test1</div>
    <div><div>test2</div></div>
  <body>
""")
    assert texts(dom.find('body > div')) == ['test1', '']
    assert texts(dom.find('body > div > div')) == ['test2']


def test_a_bit_of_everything():
    dom = DOM("""<!doctype foo>
<foo bar="ba&lt;z">
  test
  <simple class="working">easy</simple>
  <test foo="bar" id="test" />
  <!-- lala -->
  works well
  <![CDATA[ yada yada]]>
  <?boom lalalala ?>
  <a little bit broken>
  < very broken
  <br />
  more text
</foo>
""")
    assert dom.xml is False
    assert dom.tag is None
    assert dom.attr.get('foo') is None
    dom.attr['foo'] = 'bar'
    assert dom.attr.get('foo') is None
    assert dom.child_nodes()[0].type == 'doctype'
    assert dom.child_nodes()[0].content() == 'foo'
    assert (
        str(dom)
        == """<!DOCTYPE foo>
<foo bar="ba&lt;z">
  test
  <simple class="working">easy</simple>
  <test foo="bar" id="test"></test>
  <!-- lala -->
  works well
  <![CDATA[ yada yada]]>
  <?boom lalalala ?>
  <a little bit broken>
  &lt; very broken
  <br>
  more text
</a></foo>
"""
    )
    simple = dom.at('foo simple.working[class^="wor"]')
    assert simple.parent().text(recursive=True) == (
        '\n  test\n  easy\n  \n  \n  works well\n   yada yada\n  \n  \n  < very broken\n  \n  more text\n'
    )
    assert simple.tag == 'simple'
    assert simple.attr['class'] == 'working'
    assert simple.text() == 'easy'
    assert simple.parent().tag == 'foo'
    assert simple.parent().attr['bar'] == 'ba<z'
    assert simple.parent().children()[1].tag == 'test'
    assert str(simple) == '<simple class="working">easy</simple>'
    simple.parent().attr['bar'] = 'baz'
    simple.parent().attr.update({'this': 'works', 'too': 'yea'})
    assert simple.parent().attr['bar'] == 'baz'
    assert simple.parent().attr['this'] == 'works'
    assert simple.parent().attr['too'] == 'yea'
    assert dom.at('test#test').tag == 'test'
    assert dom.at('[class$="ing"]').tag == 'simple'
    assert dom.at('[class="working"]').tag == 'simple'
    assert dom.at('[class$=ing]').tag == 'simple'
    assert dom.at('[class=working][class]').tag == 'simple'
    assert dom.at('foo > simple').next().tag == 'test'
    assert dom.at('foo > simple').next().next().tag == 'a'
    assert dom.at('foo > test').previous().tag == 'simple'
    assert dom.next() is None
    assert dom.previous() is None
    assert dom.at('foo > a').next() is None
    assert dom.at('foo > simple').previous() is None
    assert [e.tag for e in dom.at('simple').ancestors()] == ['foo']
    assert dom.at('simple').ancestors()[0].xml is False


def test_nodes():
    dom = DOM('<!DOCTYPE before><p>test<![CDATA[123]]><!-- 456 --></p><?after?>')
    p = dom.at('p')
    assert [node.content() for node in p.preceding_nodes()] == ['before']
    assert [node.content() for node in p.child_nodes()[-1].preceding_nodes()] == ['test', '123']
    assert dom.preceding_nodes() == []
    assert [node.content() for node in p.following_nodes()] == ['after']
    assert dom.child_nodes()[0].following_nodes()[0].tag == 'p'
    assert dom.child_nodes()[0].following_nodes()[-1].content() == 'after'
    assert len(dom.child_nodes()[0].following_nodes()) == 2
    assert dom.following_nodes() == []
    assert p.previous_node().content() == 'before'
    assert p.previous_node().previous_node() is None
    assert p.next_node().content() == 'after'
    assert p.next_node().next_node() is None
    assert p.child_nodes()[-1].previous_node().previous_node().content() == 'test'
    assert p.child_nodes()[0].next_node().next_node().content() == ' 456 '
    nodes = dom.descendant_nodes()
    assert (nodes[0].type, nodes[0].content(), str(nodes[0])) == ('doctype', 'before', '<!DOCTYPE before>')
    assert nodes[1].tag == 'p'
    assert (nodes[2].type, nodes[2].content()) == ('text', 'test')
    assert (nodes[5].type, nodes[5].content()) == ('pi', 'after')
    assert (p.descendant_nodes()[0].type, p.descendant_nodes()[0].content()) == ('text', 'test')
    assert (p.descendant_nodes()[-1].type, p.descendant_nodes()[-1].content()) == ('comment', ' 456 ')
    text = dom.child_nodes()[1].child_nodes()[0]
    assert text.parent().tag == 'p'
    assert text.content() == 'test'
    assert str(text) == 'test'
    text.remove()
    assert (p.child_nodes()[0].type, p.child_nodes()[0].content()) == ('cdata', '123')
    assert (p.child_nodes()[1].type, p.child_nodes()[1].content()) == ('comment', ' 456 ')
    assert (dom.child_nodes()[2].type, dom.child_nodes()[2].content()) == ('pi', 'after')
    assert dom.child_nodes()[0].replace_content('again').content() == 'again'
    for node in dom.child_nodes():
        if node.type == 'pi':
            node.remove()
    assert str(dom) == '<!DOCTYPE again><p><![CDATA[123]]><!-- 456 --></p>'


def test_modify_nodes():
    dom = DOM('<script>la<la>la</script>')
    assert dom.at('script').type == 'tag'
    assert dom.at('script').child_nodes()[0].type == 'text'
    assert dom.at('script').child_nodes()[0].content() == 'la<la>la'
    assert str(dom) == '<script>la<la>la</script>'
    dom.at('script').child_nodes()[0].replace('a<b>c</b>1<b>d</b>')
    assert str(dom) == '<script>a<b>c</b>1<b>d</b></script>'
    assert dom.at('b').child_nodes()[0].append('e').content() == 'c'
    assert dom.at('b').child_nodes()[0].prepend('f').type == 'text'
    assert str(dom) == '<script>a<b>fce</b>1<b>d</b></script>'
    script = dom.at('script')
    assert script.child_nodes()[0].following()[0].tag == 'b'
    assert script.child_nodes()[0].next().content() == 'fce'
    assert script.child_nodes()[0].previous() is None
    assert script.child_nodes()[2].previous().content() == 'fce'
    assert dom.at('b').child_nodes()[1].next() is None
    assert str(script.child_nodes()[0].wrap('<i>:)</i>').root()) == '<script><i>:)a</i><b>fce</b>1<b>d</b></script>'
    assert str(dom.at('i').child_nodes()[0].wrap_content('<b></b>').root()) == (
        '<script><i>:)a</i><b>fce</b>1<b>d</b></script>'
    )
    assert str(dom.at('i').child_nodes()[0].wrap('<b></b>').root()) == (
        '<script><i><b>:)</b>a</i><b>fce</b>1<b>d</b></script>'
    )
    assert [e.tag for e in dom.at('b').child_nodes()[0].ancestors()] == ['b', 'i', 'script']
    assert dom.at('b').child_nodes()[0].append_content('g').content() == ':)g'
    assert dom.at('b').child_nodes()[0].prepend_content('h').content() == 'h:)g'
    assert str(dom) == '<script><i><b>h:)g</b>a</i><b>fce</b>1<b>d</b></script>'
    assert dom.at('script > b:last-of-type').append('<!--y-->').following_nodes()[0].content() == 'y'
    assert dom.at('i').prepend('z').preceding_nodes()[0].content() == 'z'
    assert texts(dom.at('i').following()) == ['fce', 'd']
    assert texts(dom.at('i').following('b:last-of-type')) == ['d']
    assert dom.following() == []
    assert [e.tag for e in dom.at('script > b:last-of-type').preceding()] == ['i', 'b']
    assert [e.text() for e in dom.at('script > b:last-of-type').preceding('b')] == ['fce']
    assert dom.preceding() == []
    assert str(dom) == '<script>z<i><b>h:)g</b>a</i><b>fce</b>1<b>d</b><!--y--></script>'


def test_xml_nodes():
    dom = DOM('<b>test<image /></b>', xml=True)
    assert dom.at('b').child_nodes()[0].xml is True
    dom.at('b').child_nodes()[0].replace('<br>')
    assert dom.at('b').child_nodes()[0].xml is True
    assert str(dom) == '<b><br /><image /></b>'


def test_treating_nodes_as_elements():
    dom = DOM('foo<b>bar</b>baz')
    text = dom.child_nodes()[0]
    assert text.child_nodes() == []
    assert text.descendant_nodes() == []
    assert text.children() == []
    text.strip()
    assert str(dom) == 'foo<b>bar</b>baz'
    assert text.at('b') is None
    assert text.find('*') == []
    assert text.matches('*') is False
    assert text.attr == {}
    assert text.namespace() is None
    assert text.tag is None
    assert text.text() == ''
    assert text.text(recursive=True) == ''


def test_class_and_id():
    assert DOM('<div id="id" class="class">a</div>').at('div#id.class').text() == 'a'


def test_deep_nesting():
    dom = DOM("""
<html>
  <head>
    <title>Foo</title>
  </head>
  <body>
    <div id="container">
      <div id="header">
        <div id="logo">Hello World</div>
        <div id="buttons">
          <p id="foo">Foo</p>
        </div>
      </div>
      <form>
        <div id="buttons">
          <p id="bar">Bar</p>
        </div>
      </form>
      <div id="content">More stuff</div>
    </div>
  </body>
</html>
""")
    assert [p.attr['id'] for p in dom.find('body > #container > div p[id]')] == ['foo']
    assert [p.attr['id'] for p in dom.find('p')] == ['foo', 'bar']
    ids = ['container', 'header', 'logo', 'buttons', 'buttons', 'content']
    assert [div.attr['id'] for div in dom.find('div')] == ids
    assert [e.tag for e in dom.at('p').ancestors()] == ['div', 'div', 'div', 'body', 'html']
    assert dom.at('html').ancestors() == []
    assert dom.ancestors() == []


def test_script_tag():
    assert DOM('<script charset="utf-8">alert(\'lalala\');</script>\n').at('script').text() == "alert('lalala');"


@pytest.mark.parametrize(
    'script',
    [
        ' console.log("<!--"); ',
        ' console.log("<!-- <script> -->"); ',
        ' console.log("<!-- <script> </script>"); ',
        ' console.log("<!-- <script> </script> -->"); ',
        '/* <!-- <foo --> */',
        '/* <!-- a-b --> */',
    ],
)
def test_script_tag_with_html_comment(script):
    assert DOM(f'<script>{script}</script>').at('script').text() == script


def test_html5_unquoted_values():
    dom = DOM('<div id = test foo ="bar" class=tset bar=/baz/ value baz=//>works</div>')
    assert dom.at('#test').text() == 'works'
    assert dom.at('div').text() == 'works'
    assert dom.at('[foo=bar][foo="bar"]').text() == 'works'
    assert dom.at('[foo="ba"]') is None
    assert dom.at('[foo=bar]').text() == 'works'
    assert dom.at('[foo=ba]') is None
    assert dom.at('.tset').text() == 'works'
    assert dom.at('[bar=/baz/]').text() == 'works'
    assert dom.at('[baz=//]').text() == 'works'
    assert dom.at('[value]').text() == 'works'
    assert dom.at('[value=baz]') is None


def test_html1_single_quotes_uppercase_and_whitespace():
    dom = DOM("<DIV id = 'test' foo ='bar' class= \"tset\">works</DIV>")
    assert dom.at('#test').text() == 'works'
    assert dom.at('div').text() == 'works'
    assert dom.at('[foo="bar"]').text() == 'works'
    assert dom.at('[foo="ba"]') is None
    assert dom.at('[foo=bar]').text() == 'works'
    assert dom.at('[foo=ba]') is None
    assert dom.at('.tset').text() == 'works'


def test_decoded_unicode_snowman_and_quotes_in_selector():
    dom = DOM('<div id="snow&apos;m&quot;an">☃</div>')
    assert dom.at('[id="snow\'m\\"an"]').text() == '☃'
    assert dom.at('[id="snow\'m\\22 an"]').text() == '☃'
    assert dom.at('[id="snow\'m\\000022an"]').text() == '☃'
    assert dom.at('[id="snow\'m\\22an"]') is None
    assert dom.at('[id="snow\'m\\21 an"]') is None
    assert dom.at('[id="snow\'m\\000021an"]') is None
    assert dom.at('[id="snow\'m\\000021 an"]') is None
    assert dom.at("[id='snow\\'m\"an']").text() == '☃'
    assert dom.at("[id='snow\\27m\"an']").text() == '☃'


@pytest.mark.parametrize(
    ('selector', 'text'),
    [
        ('#\\\n\\002603x', 'Snowman'),
        ('#\\2603 x', 'Snowman'),
        ('#\\\n\\2603 x', 'Snowman'),
        ('[id="\\\n\\2603 x"]', 'Snowman'),
        ('[id="\\\n\\002603x"]', 'Snowman'),
        ('[id="\\\\2603 x"]', 'Snowman'),
        ('html #\\\n\\002603x', 'Snowman'),
        ('html #\\2603 x', 'Snowman'),
        ('html #\\\n\\2603 x', 'Snowman'),
        ('html [id="\\\n\\2603 x"]', 'Snowman'),
        ('html [id="\\\n\\002603x"]', 'Snowman'),
        ('html [id="\\\\2603 x"]', 'Snowman'),
        ('#☃x', 'Snowman'),
        ('div#☃x', 'Snowman'),
        ('html div#☃x', 'Snowman'),
        ('[id^="☃"]', 'Snowman'),
        ('div[id^="☃"]', 'Snowman'),
        ('html div[id^="☃"]', 'Snowman'),
        ('html > div[id^="☃"]', 'Snowman'),
        ('[id^=☃]', 'Snowman'),
        ('div[id^=☃]', 'Snowman'),
        ('html div[id^=☃]', 'Snowman'),
        ('html > div[id^=☃]', 'Snowman'),
        ('.\\\n\\002665', 'Heart'),
        ('.\\2665', 'Heart'),
        ('html .\\\n\\002665', 'Heart'),
        ('html .\\2665', 'Heart'),
        ('html [class$="\\\n\\002665"]', 'Heart'),
        ('html [class$="\\2665"]', 'Heart'),
        ('[class$="\\\n\\002665"]', 'Heart'),
        ('[class$="\\2665"]', 'Heart'),
        ('.x', 'Heart'),
        ('html .x', 'Heart'),
        ('.♥', 'Heart'),
        ('html .♥', 'Heart'),
        ('div.♥', 'Heart'),
        ('html div.♥', 'Heart'),
        ('[class$="♥"]', 'Heart'),
        ('div[class$="♥"]', 'Heart'),
        ('html div[class$="♥"]', 'Heart'),
        ('html > div[class$="♥"]', 'Heart'),
        ('[class$=♥]', 'Heart'),
        ('div[class$=♥]', 'Heart'),
        ('html div[class$=♥]', 'Heart'),
        ('html > div[class$=♥]', 'Heart'),
        ('[class~="♥"]', 'Heart'),
        ('div[class~="♥"]', 'Heart'),
        ('html div[class~="♥"]', 'Heart'),
        ('html > div[class~="♥"]', 'Heart'),
        ('[class~=♥]', 'Heart'),
        ('div[class~=♥]', 'Heart'),
        ('html div[class~=♥]', 'Heart'),
        ('html > div[class~=♥]', 'Heart'),
        ('[class~="x"]', 'Heart'),
        ('div[class~="x"]', 'Heart'),
        ('html div[class~="x"]', 'Heart'),
        ('html > div[class~="x"]', 'Heart'),
        ('[class~=x]', 'Heart'),
        ('div[class~=x]', 'Heart'),
        ('html div[class~=x]', 'Heart'),
        ('html > div[class~=x]', 'Heart'),
    ],
)
def test_unicode_and_escaped_selectors(selector, text):
    html = '<html><div id="☃x">Snowman</div><div class="x ♥">Heart</div></html>'
    dom = DOM(html)
    assert dom.at(selector).text() == text
    assert str(dom.at('html')) == html
    assert str(dom.at('#☃x').parent()) == html
    assert str(dom.at('#☃x').root()) == html
    assert str(dom.children('html')[0]) == html
    assert dom.content() == html


def test_looks_remotely_like_html():
    dom = DOM('<!DOCTYPE H "-/W/D HT 4/E">☃<title class=test>♥</title>☃')
    assert dom.at('title').text() == '♥'
    assert dom.at('*').text() == '♥'
    assert dom.at('.test').text() == '♥'


def test_replace_elements():
    dom = DOM('<div>foo<p>lalala</p>bar</div>')
    dom.at('p').replace('<foo>bar</foo>')
    assert str(dom) == '<div>foo<foo>bar</foo>bar</div>'
    dom.at('foo').replace(DOM('text'))
    assert str(dom) == '<div>footextbar</div>'
    dom = DOM('<div>foo</div><div>bar</div>')
    for div in dom.find('div'):
        div.replace('<p>test</p>')
    assert str(dom) == '<p>test</p><p>test</p>'
    dom = DOM('<div>foo<p>lalala</p>bar</div>')
    dom.at('p').replace('')
    assert str(dom) == '<div>foobar</div>'
    dom = DOM('<p>♥</p>')
    dom.at('p').prepend('<p>foo</p>').append('<p>bar</p>')
    assert str(dom) == '<p>foo</p><p>♥</p><p>bar</p>'
    dom.at('p').replace('<b>whatever</b>')
    for p in dom.find('p'):
        p.remove()
    assert str(dom) == '<b>whatever</b>'
    dom.at('b').strip()
    assert str(dom) == 'whatever'
    dom = DOM('A<div>B<p>C<b>D<i><u>E</u></i>F</b>G</p><div>H</div></div>I')
    for element in dom.find(':not(div):not(i):not(u)'):
        element.strip()
    assert str(dom) == 'A<div>BCD<i><u>E</u></i>FG<div>H</div></div>I'
    assert str(dom.at('i')) == '<i><u>E</u></i>'
    dom = DOM('<div><div>A</div><div>B</div>C</div>')
    assert dom.at('div').at('div').text() == 'A'
    for div in dom.at('div').find('div'):
        div.strip()
    assert str(dom) == '<div>ABC</div>'


def test_replace_element_content():
    dom = DOM('<div>foo<p>lalala</p>bar</div>')
    assert str(dom.at('p').replace_content('bar')) == '<p>bar</p>'
    assert str(dom) == '<div>foo<p>bar</p>bar</div>'
    dom.at('p').replace_content(DOM('text'))
    assert str(dom) == '<div>foo<p>text</p>bar</div>'
    dom = DOM('<div><p><b>foo</b></p></div>')
    dom.at('p').replace_content(dom.find('p')[0])
    assert str(dom) == '<div><p><p><b>foo</b></p></p></div>'
    dom = DOM('<div><p>foo</p></div>')
    dom.at('p').replace_content(dom.find('div')[0])
    assert str(dom) == '<div><p><div><p>foo</p></div></p></div>'
    dom = DOM('<div>foo</div><div>bar</div>')
    for div in dom.find('div'):
        div.replace_content('<p>test</p>')
    assert str(dom) == '<div><p>test</p></div><div><p>test</p></div>'
    for p in dom.find('p'):
        p.replace_content('')
    assert str(dom) == '<div><p></p></div><div><p></p></div>'
    dom = DOM('<div><p id="☃" /></div>')
    dom.at('#☃').replace_content('♥')
    assert str(dom) == '<div><p id="☃">♥</p></div>'
    dom = DOM('<div>foo<p>lalala</p>bar</div>')
    dom.replace_content('♥')
    assert str(dom) == '♥'
    assert str(dom.replace_content('<div>foo<p>lalala</p>bar</div>')) == '<div>foo<p>lalala</p>bar</div>'
    assert str(dom.replace_content('')) == ''
    dom.replace_content('<div>foo<p>lalala</p>bar</div>')
    assert str(dom.at('p').replace_content('')) == '<p></p>'


def test_mixed_search_and_tree_walk():
    dom = DOM("""
<table>
  <tr>
    <td>text1</td>
    <td>text2</td>
  </tr>
</table>
""")
    data = [(td.tag, td.text(recursive=True)) for tr in dom.find('table tr') for td in tr.children()]
    assert data == [('td', 'text1'), ('td', 'text2')]


def test_rss():
    dom = DOM("""<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:atom="http://www.w3.org/2005/Atom" version="2.0">
  <channel>
    <title>Test Blog</title>
    <link>http://blog.example.com</link>
    <description>lalala</description>
    <generator>Mojolicious</generator>
    <item>
      <pubDate>Mon, 12 Jul 2010 20:42:00</pubDate>
      <title>Works!</title>
      <link>http://blog.example.com/test</link>
      <guid>http://blog.example.com/test</guid>
      <description>
        <![CDATA[<p>trololololo>]]>
      </description>
      <my:extension foo:id="works">
        <![CDATA[
          [awesome]]
        ]]>
      </my:extension>
    </item>
  </channel>
</rss>
""")
    assert dom.xml is True
    assert dom.find('rss')[0].attr['version'] == '2.0'
    assert [e.tag for e in dom.at('title').ancestors()] == ['channel', 'rss']
    assert dom.at('extension').attr['foo:id'] == 'works'
    for selector in ['[foo\\:id]', '[foo\\:id="works"]', '[foo\\:id*="ork"]', '[foo\\:id*="orks"]',
                     '[foo\\:id*="work"]', '[foo\\:id*="or"]']:  # fmt: skip
        assert '[awesome]]' in dom.at(selector).text()
    assert dom.find('description')[1].text() == '\n        <p>trololololo>\n      '
    assert dom.at('pubDate').text() == 'Mon, 12 Jul 2010 20:42:00'
    assert dom.at('rss').xml is True
    assert dom.at('extension').parent().xml is True
    assert dom.at('extension').root().xml is True
    assert dom.children('rss')[0].xml is True
    assert dom.at('title').ancestors()[0].xml is True


def test_namespace():
    dom = DOM("""<?xml version="1.0"?>
<bk:book xmlns='uri:default-ns'
         xmlns:bk='uri:book-ns'
         xmlns:isbn='uri:isbn-ns'>
  <bk:title>Programming Perl</bk:title>
  <comment>rocks!</comment>
  <nons xmlns=''>
    <section>Nothing</section>
  </nons>
  <meta xmlns='uri:meta-ns'>
    <isbn:number>978-0596000271</isbn:number>
  </meta>
</bk:book>
""")
    assert dom.xml is True
    assert dom.namespace() is None
    assert dom.at('book comment').namespace() == 'uri:default-ns'
    assert dom.at('book comment').text() == 'rocks!'
    assert dom.at('book nons section').namespace() == ''
    assert dom.at('book nons section').text() == 'Nothing'
    assert dom.at('book meta number').namespace() == 'uri:isbn-ns'
    assert dom.at('book meta number').text() == '978-0596000271'
    assert dom.children('bk\\:book')[0].attr['xmlns'] == 'uri:default-ns'
    assert dom.children('book')[0].attr['xmlns'] == 'uri:default-ns'
    assert dom.children('k\\:book') == []
    assert dom.children('ook') == []
    assert dom.at('k\\:book') is None
    assert dom.at('ook') is None
    assert dom.at('[xmlns\\:bk]').attr['xmlns:bk'] == 'uri:book-ns'
    assert dom.at('[s\\:bk]') is None
    assert dom.at('[k]') is None
    assert dom.at('number').ancestors('meta')[0].attr['xmlns'] == 'uri:meta-ns'
    assert dom.at('nons').matches('book > nons') is True
    assert dom.at('title').matches('book > nons > section') is False


def test_dots():
    dom = DOM("""<?xml version="1.0"?>
<foo xmlns:foo.bar="uri:first">
  <bar xmlns:fooxbar="uri:second">
    <foo.bar:baz>First</fooxbar:baz>
    <fooxbar:ya.da>Second</foo.bar:ya.da>
  </bar>
</foo>
""")
    assert dom.at('foo bar baz').text() == 'First\n    '
    assert dom.at('baz').namespace() == 'uri:first'
    assert dom.at('foo bar ya\\.da').text() == 'Second\n  '
    assert dom.at('ya\\.da').namespace() == 'uri:second'
    assert dom.at('foo').namespace() is None
    assert dom.at('[xml\\.s]') is None
    assert dom.at('b\\.z') is None


def test_yadis():
    dom = DOM("""<?xml version="1.0" encoding="UTF-8"?>
<XRDS xmlns="xri://$xrds">
  <XRD xmlns="xri://$xrd*($v*2.0)">
    <Service>
      <Type>http://o.r.g/sso/2.0</Type>
    </Service>
    <Service>
      <Type>http://o.r.g/sso/1.0</Type>
    </Service>
  </XRD>
</XRDS>
""")
    assert dom.xml is True
    assert dom.at('XRDS').namespace() == 'xri://$xrds'
    assert dom.at('XRD').namespace() == 'xri://$xrd*($v*2.0)'
    services = dom.find('XRDS XRD Service')
    assert [s.at('Type').text() for s in services] == ['http://o.r.g/sso/2.0', 'http://o.r.g/sso/1.0']
    assert [s.namespace() for s in services] == ['xri://$xrd*($v*2.0)', 'xri://$xrd*($v*2.0)']


def test_yadis_roundtrip_with_namespace():
    yadis = """<?xml version="1.0" encoding="UTF-8"?>
<xrds:XRDS xmlns="xri://$xrd*($v*2.0)" xmlns:xrds="xri://$xrds">
  <XRD>
    <Service>
      <Type>http://o.r.g/sso/3.0</Type>
    </Service>
    <xrds:Service>
      <Type>http://o.r.g/sso/4.0</Type>
    </xrds:Service>
  </XRD>
  <XRD>
    <Service>
      <Type test="23">http://o.r.g/sso/2.0</Type>
    </Service>
    <Service>
      <Type Test="23" test="24">http://o.r.g/sso/1.0</Type>
    </Service>
  </XRD>
</xrds:XRDS>
"""
    dom = DOM(yadis)
    assert dom.xml is True
    assert dom.at('XRDS').namespace() == 'xri://$xrds'
    assert dom.at('XRD').namespace() == 'xri://$xrd*($v*2.0)'
    services = dom.find('XRDS XRD Service')
    assert [s.at('Type').text() for s in services] == [
        'http://o.r.g/sso/3.0', 'http://o.r.g/sso/4.0', 'http://o.r.g/sso/2.0', 'http://o.r.g/sso/1.0'
    ]  # fmt: skip
    assert [s.namespace() for s in services] == [
        'xri://$xrd*($v*2.0)', 'xri://$xrds', 'xri://$xrd*($v*2.0)', 'xri://$xrd*($v*2.0)'
    ]  # fmt: skip
    assert dom.at('[Test="23"]').text() == 'http://o.r.g/sso/1.0'
    assert dom.at('[test="23"]').text() == 'http://o.r.g/sso/2.0'
    for selector in ['xrds\\:Service > Type', 'xrds\\3AService > Type', 'xrds\\3A Service > Type',
                     'xrds\\00003AService > Type', 'xrds\\00003A Service > Type']:  # fmt: skip
        assert texts(dom.find(selector)) == ['http://o.r.g/sso/4.0']
    assert str(dom) == yadis


def test_result_order():
    assert texts(DOM('<a><b>1</b></a><b>2</b><b>3</b>').find('b')) == ['1', '2', '3']


def test_attributes_on_multiple_lines():
    dom = DOM("<div test=23 id='a' \n class='x' foo=bar />")
    assert dom.at('div.x').attr['test'] == '23'
    assert dom.at('[foo="bar"]').attr['class'] == 'x'
    dom.at('div').attr['baz'] = None
    assert str(dom) == '<div test="23" id="a" class="x" foo="bar" baz></div>'


def test_markup_characters_in_attribute_values():
    dom = DOM("<div id=\"<a>\" \n test='='>Test<div id='><' /></div>")
    assert dom.at('div[id="<a>"]').attr['test'] == '='
    assert dom.at('[id="<a>"]').text() == 'Test'
    assert dom.at('[id="><"]').attr['id'] == '><'


def test_empty_attributes():
    dom = DOM('<div test="" test2=\'\' />')
    assert dom.at('div').attr == {'test': '', 'test2': ''}
    assert dom.at('[test]').tag == 'div'
    assert dom.at('[test2]').tag == 'div'
    assert dom.at('[test3]') is None
    assert dom.at('[test=""]').tag == 'div'
    assert dom.at('[test2=""]').tag == 'div'
    assert dom.at('[test3=""]') is None


def test_multi_line_attribute():
    dom = DOM('<div class="line1\nline2" />')
    assert dom.at('div').attr['class'] == 'line1\nline2'
    assert dom.at('.line1').tag == 'div'
    assert dom.at('.line2').tag == 'div'
    assert dom.at('.line3') is None


@pytest.mark.parametrize(
    ('href', 'value'),
    [
        ('/?foo&lt=bar', '/?foo&lt=bar'),
        ('/?f&ltoo=bar', '/?f&ltoo=bar'),
        ('/?f&lt-oo=bar', '/?f<-oo=bar'),
        ('/?foo=&lt', '/?foo=<'),
        ('/?f&lt;oo=bar', '/?f<oo=bar'),
    ],
)
def test_entities_in_attributes(href, value):
    assert DOM(f'<a href="{href}"></a>').at('a').attr['href'] == value


def test_whitespace_before_closing_bracket():
    dom = DOM('<div >content</div>')
    assert dom.at('div').text() == 'content'
    assert dom.at('div').content() == 'content'


def test_class_with_hyphen():
    dom = DOM('<div class="a">A</div><div class="a-1">A1</div>')
    assert texts(dom.find('.a')) == ['A']
    assert texts(dom.find('.a-1')) == ['A1']


def test_defined_but_false_text():
    dom = DOM('<div><div id="a">A</div><div id="b">B</div></div><div id="0">0</div>')
    assert texts(dom.find('div[id]')) == ['A', 'B', '0']


def test_empty_tags():
    dom = DOM('<hr /><br/><br id="br"/><br />')
    assert str(dom) == '<hr><br><br id="br"><br>'
    assert dom.at('br').content() == ''


def test_inner_xml():
    dom = DOM('<a>xxx<x>x</x>xxx</a>')
    assert dom.at('a').content() == 'xxx<x>x</x>xxx'
    assert dom.content() == '<a>xxx<x>x</x>xxx</a>'


def test_multiple_selectors():
    dom = DOM('<div id="a">A</div><div id="b">B</div><div id="c">C</div><p>D</p>')
    assert texts(dom.find('p, div')) == ['A', 'B', 'C', 'D']
    assert texts(dom.find('#a, #c')) == ['A', 'C']
    assert texts(dom.find('div#a, div#b')) == ['A', 'B']
    assert texts(dom.find('div[id="a"], div[id="c"]')) == ['A', 'C']
    dom = DOM('<div id="☃">A</div><div id="b">B</div><div id="♥x">C</div>')
    assert texts(dom.find('#☃, #♥x')) == ['A', 'C']
    assert texts(dom.find('div#☃, div#b')) == ['A', 'B']
    assert texts(dom.find('div[id="☃"], div[id="♥x"]')) == ['A', 'C']


def test_multiple_attributes():
    dom = DOM("""
<div foo="bar" bar="baz">A</div>
<div foo="bar">B</div>
<div foo="bar" bar="baz">C</div>
<div foo="baz" bar="baz">D</div>
""")
    assert texts(dom.find('div[foo="bar"][bar="baz"]')) == ['A', 'C']
    assert texts(dom.find('div[foo^="b"][foo$="r"]')) == ['A', 'B', 'C']
    assert dom.at('[foo="bar"]').previous() is None
    assert dom.at('[foo="bar"]').next().text() == 'B'
    assert dom.at('[foo="bar"]').next().previous().text() == 'A'
    assert dom.at('[foo="bar"]').next().next().next().next() is None


def test_pseudo_classes():
    dom = DOM("""
<form action="/foo">
    <input type="text" name="user" value="test" />
    <input type="checkbox" checked="checked" name="groovy">
    <select name="a">
        <option value="b">b</option>
        <optgroup label="c">
            <option value="d">d</option>
            <option selected="selected" value="e">E</option>
            <option value="f">f</option>
        </optgroup>
        <option value="g">g</option>
        <option selected value="h">H</option>
    </select>
    <input type="submit" value="Ok!" />
    <input type="checkbox" checked name="I">
    <p id="content">test 123</p>
    <p id="no_content"><? test ?><!-- 123 --></p>
</form>
""")
    for selector in [':root', '*:root', 'form:root']:
        assert [e.tag for e in dom.find(selector)] == ['form']
    checked = dom.find(':checked')
    assert len(checked) == 4
    assert checked[0].attr['name'] == 'groovy'
    assert checked[1].text() == 'E'
    assert checked[2].text() == 'H'
    assert checked[3].attr['name'] == 'I'
    assert dom.find('*:checked')[1].text() == 'E'
    assert dom.find('option:checked')[0].attr['value'] == 'e'
    assert [e.attr['value'] for e in dom.find('option[selected]')] == ['e', 'h']
    for selector in [':checked[value="e"]', '*:checked[value="e"]', 'option:checked[value="e"]']:
        assert texts(dom.find(selector)) == ['E']
    for selector in ['optgroup option:checked[value="e"]', 'select option:checked[value="e"]',
                     'select :checked[value="e"]', 'optgroup > :checked[value="e"]',
                     'select *:checked[value="e"]', 'optgroup > *:checked[value="e"]']:  # fmt: skip
        assert dom.at(selector).text() == 'E'
    assert dom.find(':empty')[0].attr['name'] == 'user'
    assert dom.find('input:empty')[0].attr['name'] == 'user'
    assert dom.at(':empty[type^="ch"]').attr['name'] == 'groovy'
    assert dom.at('p').attr['id'] == 'content'
    assert dom.at('p:empty').attr['id'] == 'no_content'


@pytest.mark.parametrize(
    ('selector', 'expected'),
    [
        ('li:nth-child(odd)', 'ACEG'),
        ('li:NTH-CHILD(ODD)', 'ACEG'),
        ('li:nth-last-child(odd)', 'BDFH'),
        ('li:nth-child(2n+1)', 'ACEG'),
        ('li:nth-child(2n + 1)', 'ACEG'),
        ('li:nth-last-child(2n+1)', 'BDFH'),
        ('li:nth-child(even)', 'BDFH'),
        ('li:NTH-CHILD(EVEN)', 'BDFH'),
        ('li:nth-last-child( even )', 'ACEG'),
        ('li:nth-child(2n+2)', 'BDFH'),
        ('li:nTh-chILd(2N+2)', 'BDFH'),
        ('li:nth-child( 2n + 2 )', 'BDFH'),
        ('li:nth-last-child(2n+2)', 'ACEG'),
        ('li:nth-child(4n+1)', 'AE'),
        ('li:nth-last-child(4n+1)', 'DH'),
        ('li:nth-child(4n+4)', 'DH'),
        ('li:nth-last-child(4n+4)', 'AE'),
        ('li:nth-child(4n)', 'DH'),
        ('li:nth-child( 4n )', 'DH'),
        ('li:nth-last-child(4n)', 'AE'),
        ('li:nth-child(5n-2)', 'CH'),
        ('li:nth-child( 5n - 2 )', 'CH'),
        ('li:nth-last-child(5n-2)', 'AF'),
        ('li:nth-child(-n+3)', 'ABC'),
        ('li:nth-child( -n + 3 )', 'ABC'),
        ('li:nth-last-child(-n+3)', 'FGH'),
        ('li:nth-child(-1n+3)', 'ABC'),
        ('li:nth-last-child(-1n+3)', 'FGH'),
        ('li:nth-child(3n)', 'CF'),
        ('li:nth-last-child(3n)', 'CF'),
        ('li:NTH-LAST-CHILD(3N)', 'CF'),
        ('li:Nth-Last-Child(3N)', 'CF'),
        ('li:nth-child( 3 )', 'C'),
        ('li:nth-last-child( +3 )', 'F'),
        ('li:nth-child(1n+0)', 'ABCDEFGH'),
        ('li:nth-child(1n-0)', 'ABCDEFGH'),
        ('li:nth-child(n+0)', 'ABCDEFGH'),
        ('li:nth-child(n)', 'ABCDEFGH'),
        ('li:NTH-CHILD(N+0)', 'ABCDEFGH'),
        ('li:Nth-Child(N+0)', 'ABCDEFGH'),
        ('li:nth-child(0n+1)', 'A'),
        ('li:nth-child(0n+0)', ''),
        ('li:nth-child(0)', ''),
        ('li:nth-child()', ''),
        ('li:nth-child(whatever)', ''),
        ('li:whatever(whatever)', ''),
    ],
)
def test_more_pseudo_classes(selector, expected):
    dom = DOM('<ul>\n' + ''.join(f'    <li>{c}</li>\n' for c in 'ABCDEFGH') + '</ul>\n')
    assert ''.join(texts(dom.find(selector))) == expected
    assert dom.find(':nth-child(odd)')[0].tag == 'ul'
    assert dom.find(':nth-child(odd)')[1].text() == 'A'
    assert dom.find(':nth-child(1)')[0].tag == 'ul'
    assert dom.find(':nth-child(1)')[1].text() == 'A'
    assert dom.find(':nth-last-child(odd)')[0].tag == 'ul'
    assert dom.find(':nth-last-child(odd)')[-1].text() == 'H'
    assert dom.find(':nth-last-child(1)')[0].tag == 'ul'
    assert dom.find(':nth-last-child(1)')[1].text() == 'H'


@pytest.mark.parametrize(
    ('selector', 'expected'),
    [
        ('ul :nth-child(odd)', ['A', 'C', 'E', 'G', 'I']),
        ('li:nth-of-type(odd)', ['A', 'E', 'H']),
        ('ul li:not(:first-child, :last-child)', ['C', 'E', 'F', 'H']),
        ('ul li:is(:first-child, :last-child)', ['A', 'I']),
        ('li:nth-last-of-type( odd )', ['C', 'F', 'I']),
        ('p:nth-of-type(odd)', ['B', 'G']),
        ('p:nth-last-of-type(odd)', ['B', 'G']),
        ('ul :nth-child(1)', ['A']),
        ('ul :first-child', ['A']),
        ('p:nth-of-type(1)', ['B']),
        ('p:first-of-type', ['B']),
        ('li:nth-of-type(1)', ['A']),
        ('li:first-of-type', ['A']),
        ('ul :nth-last-child(-n+1)', ['I']),
        ('ul :last-child', ['I']),
        ('p:nth-last-of-type(-n+1)', ['G']),
        ('p:last-of-type', ['G']),
        ('li:nth-last-of-type(-n+1)', ['I']),
        ('li:last-of-type', ['I']),
        ('ul :nth-child(-n+3):not(li)', ['B']),
        ('ul :nth-child(-n+3):NOT(li)', ['B']),
        ('ul :nth-child(-n+3):not(:first-child)', ['B', 'C']),
        ('ul :nth-child(-n+3):not(.♥)', ['A', 'B']),
        ('ul :nth-child(-n+3):not([class$="♥"])', ['A', 'B']),
        ('ul :nth-child(-n+3):not(li[class$="♥"])', ['A', 'B']),
        ('ul :nth-child(-n+3):not([class$="♥"][class^="test"])', ['A', 'B']),
        ('ul :nth-child(-n+3):not(*[class$="♥"])', ['A', 'B']),
        ('ul :nth-child(-n+3):not(:nth-child(-n+2))', ['C']),
        ('ul :nth-child(-n+3):not(:nth-child(1)):not(:nth-child(2))', ['C']),
        (':only-child', ['J']),
        ('div :only-of-type', ['J', 'K']),
        ('div:only-child', ['J']),
        ('div div:only-of-type', ['J', 'K']),
        ('div :nth-child(-n+2)', ['J', 'Mojo!', 'K']),
    ],
)
def test_even_more_pseudo_classes(selector, expected):
    dom = DOM("""
<ul>
    <li>A</li>
    <p>B</p>
    <li class="test ♥">C</li>
    <p>D</p>
    <li>E</li>
    <li>F</li>
    <p>G</p>
    <li>H</li>
    <li>I</li>
</ul>
<div>
    <div class="☃">J</div>
</div>
<div>
    <a href="http://mojolicious.org">Mojo!</a>
    <div class="☃">K</div>
    <a href="http://mojolicious.org">Mojolicious!</a>
</div>
""")
    assert texts(dom.find(selector)) == expected


def test_links():
    dom = DOM("""
<a>A</a>
<a href=/>B</a>
<link rel=C>
<link href=/ rel=D>
<area alt=E>
<area href=/ alt=F>
<div href=borked>very borked</div>
""")
    for pseudo_class in ['any-link', 'link', 'visited']:
        assert [e.tag for e in dom.find(f':{pseudo_class}')] == ['a', 'link', 'area']
        assert dom.at(f'a:{pseudo_class}').text() == 'B'
        assert dom.at(f'link:{pseudo_class}').attr['rel'] == 'D'
        assert dom.at(f'area:{pseudo_class}').attr['alt'] == 'F'


def test_sibling_combinator():
    dom = DOM("""
<ul>
    <li>A</li>
    <p>B</p>
    <li>C</li>
</ul>
<h1>D</h1>
<p id="♥">E</p>
<p id="☃">F<b>H</b></p>
<div>G</div>
""")
    for selector, text in [
        ('li ~ p', 'B'), ('li + p', 'B'), ('h1 ~ p ~ p', 'F'), ('h1 + p ~ p', 'F'), ('h1 ~ p + p', 'F'),
        ('h1 + p + p', 'F'), ('h1  +  p+p', 'F'), ('ul > li ~ li', 'C'), ('ul li ~ li', 'C'), ('ul>li~li', 'C'),
        ('h1 ~ div', 'G'), ('p + div', 'G'), ('ul + h1 + p + p + div', 'G'), ('ul + h1 ~ p + div', 'G'),
        ('h1 ~ #♥', 'E'), ('h1 + #♥', 'E'), ('#♥~#☃', 'F'), ('#♥+#☃', 'F'), ('#♥+#☃>b', 'H'),
        ('#♥ + #☃ + :nth-last-child(1)', 'G'), ('#♥ ~ #☃ + :nth-last-child(1)', 'G'),
        ('#♥ + #☃ ~ :nth-last-child(1)', 'G'), ('#♥ ~ #☃ ~ :nth-last-child(1)', 'G'),
        ('#♥ + :nth-last-child(2)', 'F'), ('#♥ ~ :nth-last-child(2)', 'F'), ('#♥ + #☃ + *:nth-last-child(1)', 'G'),
        ('#♥ ~ #☃ + *:nth-last-child(1)', 'G'), ('#♥ + #☃ ~ *:nth-last-child(1)', 'G'),
        ('#♥ ~ #☃ ~ *:nth-last-child(1)', 'G'), ('#♥ + *:nth-last-child(2)', 'F'), ('#♥ ~ *:nth-last-child(2)', 'F')
    ]:  # fmt: skip
        assert dom.at(selector).text() == text, selector
    for selector in ['ul li li', 'ul ~ li ~ li', 'ul + li ~ li', 'ul > li + li', 'h1 + div', '#♥ > #☃', '#♥ #☃']:
        assert dom.at(selector) is None, selector
    assert dom.at('#♥').matches('h1 + p') is True
    assert dom.at('#☃').matches('h1 + p') is False
    assert dom.at('h1').matches('h1 + p') is False
    assert dom.at('#☃').matches('h1 ~ p') is True
    assert dom.at('#♥').matches('h1 ~ p') is True
    assert dom.at('div').matches('h1 ~ p') is False
    assert dom.matches('h1 + p') is False


@pytest.mark.parametrize(
    'selector', ['ul li', 'ul\tli', 'ul \tli', 'ul\t li', 'ul\t\tli', 'ul\nli', 'ul\rli', 'ul\fli']
)
def test_whitespace_as_descendant_combinator(selector):
    assert DOM('<ul> <li>Ax1</li> </ul>').at(selector).text() == 'Ax1'
    assert texts(DOM('<ul><li>A</li><li>B</li></ul>').find('ul\tli')) == ['A', 'B']
    assert DOM('<ul><li>Ax1</li></ul>').at('ul\t>\tli').text() == 'Ax1'
    assert DOM('<ul><li>Ax1</li></ul>').at('ul\n>\nli').text() == 'Ax1'


def test_scoped_selectors():
    dom = DOM("""
<p>Zero</p>
<div>
  <p>One</p>
  <p>Two</p>
  <p><a href="#">Link</a></p>
</div>
<div>
  <p>Three</p>
  <p>Four</p>
  <i>Six</i>
</div>
<p>Five</p>
""")
    div, last_div = dom.at('div'), dom.find('div')[-1]
    assert dom.at('div p').at(':scope').text() == 'One'
    assert div.at(':scope p').text() == 'One'
    assert div.at(':scope > p').text() == 'One'
    assert div.at('> p').text() == 'One'
    assert dom.at('div p').at('+ p').text() == 'Two'
    assert dom.at('div p').at('~ p').text() == 'Two'
    assert dom.at('div p').at('~ p a').text() == 'Link'
    assert div.at(':scope a').text() == 'Link'
    assert div.at(':scope > a') is None
    assert div.at(':scope > p > a').text() == 'Link'
    assert last_div.at(':scope p').text() == 'Three'
    assert last_div.at(':scope > p').text() == 'Three'
    assert last_div.at('> p').text() == 'Three'
    assert dom.at('div p').at(':scope + p').text() == 'Two'
    assert div.at(':scope > p:nth-child(2), p a').text() == 'Two'
    assert div.at('p, :scope > p:nth-child(2)').text() == 'One'
    assert div.at('p:not(:scope > *)').text() == 'Zero'
    assert dom.at('div p:nth-child(2)').at('*:is(:scope)').text() == 'Two'
    assert div.at('div p, ~ p').text() == 'Five'
    assert dom.at('> p').text() == 'Zero'
    assert dom.at(':scope') is None
    assert dom.at(':scope p').text() == 'Zero'
    assert dom.at(':scope div p').text() == 'One'
    assert dom.at(':scope p a').text() == 'Link'
    assert dom.at('> p').at('p ~ :scope') is None
    assert dom.at('> p:last-child').at('p ~ :scope').text() == 'Five'
    assert dom.at('p:has(+ i)').text() == 'Four'
    assert dom.at('p:has(:scope ~ i)').text() == 'Three'
    assert dom.at('div:has(i) p').text() == 'Three'
    assert dom.at('div:has(> i) p').text() == 'Three'
    assert dom.find('div:not(:has(i)) > p')[-1].text(recursive=True) == 'Link'
    assert dom.find('div:has(:not(p)) > p')[-1].text(recursive=True) == 'Four'


def test_text_matching():
    dom = DOM("""
<p>Zero</p>
<div>
  <p>One&lt;Two&gt;</p>
  <div>Two<!-- Three -->Four</div>
  <p>Five Six<a href="#">Seven</a>Eight</p>
</div>
""")
    assert dom.at(':text(ero)').text() == 'Zero'
    assert dom.at(':text(Zero)').text() == 'Zero'
    assert dom.at('p:text(Zero)').text() == 'Zero'
    assert dom.at('div:text(Zero)') is None
    assert dom.at('p:text(w)').text() == 'One<Two>'
    assert dom.at(':text(<Two>)').text() == 'One<Two>'
    assert dom.at(':text(Sev)').text() == 'Seven'
    assert dom.at(':text(/^Seven$/)').text() == 'Seven'
    assert dom.at('p a:text(even)').text() == 'Seven'
    assert dom.at(':text(v) :text(e)').text() == 'Seven'
    assert dom.at(':text(eight)').text(recursive=True) == 'Five SixSevenEight'
    assert dom.at(':text(/Ei.ht/)').text(recursive=True) == 'Five SixSevenEight'
    assert dom.at(':text(/(?i:ei.ht)/)').text(recursive=True) == 'Five SixSevenEight'
    for selector in [':text(v) :text(x)', 'div:text(x)', ':text(three)', ':text(/three/)', ':text(/zero/)']:
        assert dom.at(selector) is None, selector


def test_adding_nodes():
    dom = DOM("""<ul>
    <li>A</li>
    <p>B</p>
    <li>C</li>
</ul>
<div>D</div>
""")
    dom.at('li').append('<p>A1</p>23')
    assert (
        str(dom)
        == """<ul>
    <li>A</li><p>A1</p>23
    <p>B</p>
    <li>C</li>
</ul>
<div>D</div>
"""
    )
    dom.at('li').prepend('24').prepend('<div>A-1</div>25')
    result = """<ul>
    24<div>A-1</div>25<li>A</li><p>A1</p>23
    <p>B</p>
    <li>C</li>
</ul>
<div>D</div>
"""
    assert str(dom) == result
    assert dom.at('div').text() == 'A-1'
    assert dom.at('iv') is None
    assert dom.prepend('l').prepend('alal').prepend('a').type == 'root'
    assert str(dom) == result
    assert dom.append('lalala').type == 'root'
    assert str(dom) == result
    for div in dom.find('div'):
        div.append('works')
    assert (
        str(dom)
        == """<ul>
    24<div>A-1</div>works25<li>A</li><p>A1</p>23
    <p>B</p>
    <li>C</li>
</ul>
<div>D</div>works
"""
    )
    dom.at('li').prepend_content('A3<p>A2</p>').prepend_content('A4')
    assert dom.at('li').text() == 'A4A3A'
    dom.find('li')[1].append_content('<p>C2</p>C3').append_content(' C4').append_content('C5')
    assert dom.find('li')[1].text() == 'CC3 C4C5'
    assert (
        str(dom)
        == """<ul>
    24<div>A-1</div>works25<li>A4A3<p>A2</p>A</li><p>A1</p>23
    <p>B</p>
    <li>C<p>C2</p>C3 C4C5</li>
</ul>
<div>D</div>works
"""
    )


def test_optional_head_and_body_tags():
    dom = DOM('<html>\n  <head>\n    <title>foo</title>\n  <body>bar\n')
    assert dom.at('html > head > title').text() == 'foo'
    assert dom.at('html > body').text() == 'bar\n'


def test_optional_p_tag():
    dom = DOM("""
<div>
  <p>A</p>
  <P>B
  <p>C</p>
  <p>D<div>X</div>
  <p>E<img src="foo.png">
  <p>F<br>G
  <p>H
</div>
""")
    assert texts(dom.find('div > p')) == ['A', 'B\n  ', 'C', 'D', 'E\n  ', 'FG\n  ', 'H\n']
    assert dom.find('div > p > p') == []
    assert dom.at('div > p > img').attr['src'] == 'foo.png'
    assert dom.at('div > div').text() == 'X'


def test_optional_dt_and_dd_tags():
    dom = DOM('<dl>\n  <dt>A</dt>\n  <DD>B\n  <dt>C</dt>\n  <dd>D\n  <dt>E\n  <dd>F\n</dl>\n')
    assert texts(dom.find('dl > dt')) == ['A', 'C', 'E\n  ']
    assert texts(dom.find('dl > dd')) == ['B\n  ', 'D\n  ', 'F\n']


def test_optional_rp_and_rt_tags():
    dom = DOM('<ruby>\n  <rp>A</rp>\n  <RT>B\n  <rp>C</rp>\n  <rt>D\n  <rp>E\n  <rt>F\n</ruby>\n')
    assert texts(dom.find('ruby > rp')) == ['A', 'C', 'E\n  ']
    assert texts(dom.find('ruby > rt')) == ['B\n  ', 'D\n  ', 'F\n']


def test_optional_optgroup_and_option_tags():
    dom = DOM("""
<div>
  <optgroup>A
    <option id="foo">B
    <option>C</option>
    <option>D
  <OPTGROUP>E
    <option>F
  <optgroup>G
    <option>H
</div>
""")
    assert texts(dom.find('div > optgroup')) == ['A\n    \n    ', 'E\n    ', 'G\n    ']
    assert dom.find('div > optgroup > #foo')[0].text() == 'B\n    '
    assert texts(dom.find('div > optgroup > option')) == ['B\n    ', 'C', 'D\n  ', 'F\n  ', 'H\n']


def test_optional_thead_tbody_tfoot_tr_th_and_td_tags():
    dom = DOM("""
<table>
  <thead>
    <tr>
      <th>A</th>
      <th>D
  <tfoot>
    <tr>
      <td>C
  <tbody>
    <tr>
      <td>B
</table>
""")
    assert texts(dom.find('table > thead > tr > th')) == ['A', 'D\n  ']
    assert dom.at('table > tbody > tr > td').text() == 'B\n'
    assert dom.at('table > tfoot > tr > td').text() == 'C\n  '


def test_optional_colgroup_thead_tbody_tr_th_and_td_tags():
    dom = DOM("""
<table>
  <col id=morefail>
  <col id=fail>
  <colgroup>
    <col id=foo />
    <col class=foo>
  <colgroup>
    <col id=bar>
  </colgroup>
  <thead>
    <tr>
      <th>A</th>
      <th>D
  <tbody>
    <tr>
      <td>B
  <tbody>
    <tr>
      <td>E
</table>
""")
    assert [col.attr['id'] for col in dom.find('table > col')] == ['morefail', 'fail']
    assert [col.attr for col in dom.find('table > colgroup > col')] == [{'id': 'foo'}, {'class': 'foo'}, {'id': 'bar'}]
    assert texts(dom.find('table > thead > tr > th')) == ['A', 'D\n  ']
    assert texts(dom.find('table > tbody > tr > td')) == ['B\n  ', 'E\n']

    dom = DOM("""
<table>
  <colgroup>
    <col id=foo />
    <col class=foo>
  <colgroup>
    <col id=bar>
  </colgroup>
  <tbody>
    <tr>
      <td>B
</table>
""")
    assert [col.attr for col in dom.find('table > colgroup > col')] == [{'id': 'foo'}, {'class': 'foo'}, {'id': 'bar'}]
    assert dom.at('table > tbody > tr > td').text() == 'B\n'


def test_optional_tr_and_td_tags():
    dom = DOM("""
<table>
    <tr>
      <td>A
      <td>B</td>
    <tr>
      <td>C
    </tr>
    <tr>
      <td>D
</table>
""")
    assert texts(dom.find('table > tr > td')) == ['A\n      ', 'B', 'C\n    ', 'D\n']


def test_real_world_table():
    dom = DOM("""
<html>
  <head>
    <title>Real World!</title>
  <body>
    <p>Just a test
    <table class=RealWorld>
      <thead>
        <tr>
          <th class=one>One
          <th class=two>Two
          <th class=three>Three
          <th class=four>Four
      <tbody>
        <tr>
          <td class=alpha>Alpha
          <td class=beta>Beta
          <td class=gamma><a href="#gamma">Gamma</a>
          <td class=delta>Delta
        <tr>
          <td class=alpha>Alpha Two
          <td class=beta>Beta Two
          <td class=gamma><a href="#gamma-two">Gamma Two</a>
          <td class=delta>Delta Two
    </table>
""")
    assert dom.at('html > head > title').text() == 'Real World!'
    assert dom.at('html > body > p').text() == 'Just a test\n    '
    assert dom.at('p').text() == 'Just a test\n    '
    assert dom.at('thead > tr > .three').text() == 'Three\n          '
    assert dom.at('thead > tr > .four').text() == 'Four\n      '
    assert dom.at('tbody > tr > .beta').text() == 'Beta\n          '
    assert dom.at('tbody > tr > .gamma').text() == '\n          '
    assert texts(dom.find('tbody > tr > .gamma > a')) == ['Gamma', 'Gamma Two']
    assert dom.find('tbody > tr > .alpha')[1].text() == 'Alpha Two\n          '
    tds = [td for first in dom.find('tr > td:nth-child(1)') for td in first.following(':nth-child(even)')]
    following = [td.text(recursive=True) for td in tds]
    assert following == ['Beta\n          ', 'Delta\n        ', 'Beta Two\n          ', 'Delta Two\n    ']


def test_real_world_list():
    dom = DOM("""
<html>
  <head>
    <title>Real World!</title>
  <body>
    <ul>
      <li>
        Test
        <br>
        123
        <p>

      <li>
        Test
        <br>
        321
        <p>
      <li>
        Test
        3
        2
        1
        <p>
    </ul>
""")
    assert dom.at('html > head > title').text() == 'Real World!'
    items, paragraphs = dom.find('body > ul > li'), dom.find('body > ul > li > p')
    assert items[0].text() == '\n        Test\n        \n        123\n        '
    assert paragraphs[0].text() == '\n\n      '
    assert items[1].text() == '\n        Test\n        \n        321\n        '
    assert paragraphs[1].text() == '\n      '
    assert items[1].text(recursive=True) == '\n        Test\n        \n        321\n        \n      '
    assert paragraphs[1].text(recursive=True) == '\n      '
    assert items[2].text() == '\n        Test\n        3\n        2\n        1\n        '
    assert paragraphs[2].text() == '\n    '
    assert items[2].text(recursive=True) == '\n        Test\n        3\n        2\n        1\n        \n    '
    assert paragraphs[2].text(recursive=True) == '\n    '


def test_advanced_whitespace_trimming():
    dom = DOM("""
<html>
  <head>
    <title>Real World!</title>
  <body>
    <div>foo <strong>bar</strong>.</div>
    <div>foo<strong>, bar</strong>baz<strong>; yada</strong>.</div>
    <div>foo<strong>: bar</strong>baz<strong>? yada</strong>!</div>
""")
    assert dom.at('html > head > title').text() == 'Real World!'
    divs = dom.find('body > div')
    assert [div.text(recursive=True) for div in divs] == ['foo bar.', 'foo, barbaz; yada.', 'foo: barbaz? yada!']
    assert texts(divs) == ['foo .', 'foobaz.', 'foobaz!']


def test_real_world_javascript_and_css():
    dom = DOM("""
<html>
  <head>
    <style test=works>#style { foo: style('<test>'); }</style>
    <script>
      if (a < b) {
        alert('<123>');
      }
    </script>
  <body>Foo!</body>
""")
    assert dom.at('html > body').text() == 'Foo!'
    assert dom.at('html > head > style').text() == "#style { foo: style('<test>'); }"
    assert dom.at('html > head > script').text() == "\n      if (a < b) {\n        alert('<123>');\n      }\n    "


def test_more_real_world_javascript():
    dom = DOM("""<!DOCTYPE html>
<html>
  <head>
    <title>Foo</title>
    <script src="/js/one.js"></script>
    <script src="/js/two.js"></script>
    <script src="/js/three.js"></script>
  </head>
  <body>Bar</body>
</html>
""")
    assert dom.at('title').text() == 'Foo'
    scripts = dom.find('html > head > script')
    assert [s.attr['src'] for s in scripts] == ['/js/one.js', '/js/two.js', '/js/three.js']
    assert scripts[2].text() == ''
    assert dom.at('html > body').text() == 'Bar'

    dom = DOM("""<!DOCTYPE html>
<html>
  <head>
    <title>Foo</title>
    <script src="/js/one.js"></script>
    <script src="/js/two.js"></script>
    <script src="/js/three.js">
  </head>
  <body>Bar</body>
</html>
""")
    assert dom.at('title').text() == 'Foo'
    scripts = dom.find('html > head > script')
    assert [s.attr['src'] for s in scripts] == ['/js/one.js', '/js/two.js', '/js/three.js']
    assert scripts[2].text() == '\n  </head>\n  <body>Bar</body>\n</html>\n'


def test_inline_dtd():
    dom = DOM("""<?xml version="1.0"?>
<!-- This is a Test! -->
  <!DOCTYPE root [
    <!ELEMENT root (#PCDATA)>
    <!ATTLIST root att CDATA #REQUIRED>
  ]>
<root att="test">
  <![CDATA[<hello>world</hello>]]>
</root>
""")
    assert dom.xml is True
    assert dom.at('root').attr['att'] == 'test'
    doctype = next(node for node in dom.child_nodes() if node.type == 'doctype')
    assert doctype.content() == 'root [\n    <!ELEMENT root (#PCDATA)>\n    <!ATTLIST root att CDATA #REQUIRED>\n  ]'
    assert dom.at('root').text() == '\n  <hello>world</hello>\n'

    dom = DOM("""<!doctype book
  SYSTEM "usr.dtd"
  [
    <!ENTITY test "yeah">
  ]>
<foo />
""")
    assert dom.child_nodes()[0].content() == 'book\n  SYSTEM "usr.dtd"\n  [\n    <!ENTITY test "yeah"'
    assert dom.child_nodes()[1].content() == '\n  ]>\n'
    assert dom.xml is False
    assert str(dom.at('foo')) == '<foo></foo>'

    dom = DOM("""<?xml version="1.0" encoding = 'utf-8'?>
  <!DOCTYPE foo [
    <!ELEMENT foo ANY>
    <!ATTLIST foo xml:lang CDATA #IMPLIED>
    <!ENTITY % e SYSTEM "myentities.ent">
    %myentities;
  ]  >
<foo xml:lang="de">Check!</fOo>
""")
    assert dom.xml is True
    doctype = next(node for node in dom.child_nodes() if node.type == 'doctype')
    assert doctype.content() == (
        'foo [\n    <!ELEMENT foo ANY>\n    <!ATTLIST foo xml:lang CDATA #IMPLIED>\n'
        '    <!ENTITY % e SYSTEM "myentities.ent">\n    %myentities;\n  ]  '
    )
    assert dom.at('foo').attr['xml:lang'] == 'de'
    assert dom.at('foo').text() == 'Check!\n'

    dom = DOM(
        """<!DOCTYPE TESTSUITE PUBLIC "my.dtd" 'mhhh' [
    <!ELEMENT foo ANY>
    <!ATTLIST foo bar ENTITY 'true'>
    <!ENTITY system_entities SYSTEM 'systems.xml'>
    <!ENTITY leertaste '&#32;'>
    <!-- This is a comment -->
    <!NOTATION hmmm SYSTEM "hmmm">
  ]   >
<?check for-nothing?>
<foo bar='false'>&leertaste;!!!</foo>
""",
        xml=True,
    )
    assert (
        dom.child_nodes()[0].content()
        == """TESTSUITE PUBLIC "my.dtd" 'mhhh' [
    <!ELEMENT foo ANY>
    <!ATTLIST foo bar ENTITY 'true'>
    <!ENTITY system_entities SYSTEM 'systems.xml'>
    <!ENTITY leertaste '&#32;'>
    <!-- This is a comment -->
    <!NOTATION hmmm SYSTEM "hmmm">
  ]   """
    )
    assert dom.at('foo').attr['bar'] == 'false'


def test_broken_font_block_and_useless_end_tags():
    dom = DOM("""
<html>
  <head><title>Test</title></head>
  <body>
    <table>
      <tr><td><font>test</td></font></tr>
      </tr>
    </table>
  </body>
</html>
""")
    assert dom.at('html > head > title').text() == 'Test'
    assert dom.at('html body table tr td > font').text() == 'test'


def test_different_broken_font_block():
    dom = DOM("""
<html>
  <head><title>Test</title></head>
  <body>
    <font>
    <table>
      <tr>
        <td>test1<br></td></font>
        <td>test2<br>
    </table>
  </body>
</html>
""")
    assert dom.at('html > head > title').text() == 'Test'
    assert texts(dom.find('html > body > font > table > tr > td')) == ['test1', 'test2\n    ']


def test_broken_font_and_div_blocks():
    dom = DOM("""
<html>
  <head><title>Test</title></head>
  <body>
    <font>
    <div>test1<br>
      <div>test2<br></font>
    </div>
  </body>
</html>
""")
    assert dom.at('html head title').text() == 'Test'
    assert dom.at('html body font > div').text() == 'test1\n      \n  '
    assert dom.at('html body font > div > div').text() == 'test2\n    '


def test_broken_div_blocks():
    dom = DOM("""
<html>
<head><title>Test</title></head>
<body>
  <div>
  <table>
    <tr><td><div>test</td></div></tr>
    </div>
  </table>
</body>
</html>
""")
    assert dom.at('html head title').text() == 'Test'
    assert dom.at('html body div table tr td > div').text() == 'test'


def test_and_another_broken_font_block():
    dom = DOM("""
<html>
  <head><title>Test</title></head>
  <body>
    <table>
      <tr>
        <td><font><br>te<br>st<br>1</td></font>
        <td>x1<td><img>tes<br>t2</td>
        <td>x2<td><font>t<br>est3</font></td>
      </tr>
    </table>
  </body>
</html>
""")
    assert dom.at('html > head > title').text() == 'Test'
    assert texts(dom.find('html body table tr > td'))[:4] == ['', 'x1', 'test2', 'x2']
    assert len(dom.find('html body table tr > td')) == 5
    assert texts(dom.find('html body table tr > td > font')) == ['test1', 'test3']
    assert (
        str(dom)
        == """
<html>
  <head><title>Test</title></head>
  <body>
    <table>
      <tr>
        <td><font><br>te<br>st<br>1</font></td>
        <td>x1</td><td><img>tes<br>t2</td>
        <td>x2</td><td><font>t<br>est3</font></td>
      </tr>
    </table>
  </body>
</html>
"""
    )


def test_collection_of_wonderful_screwups():
    dom = DOM("""<!DOCTYPE html>
<html lang="en">
  <head><title>Wonderful Screwups</title></head>
  <body id="screw-up">
    <div>
      <div class="ewww">
        <a href="/test" target='_blank'><img src="/test.png"></a>
        <a href='/real bad' screwup: http://localhost/bad' target='_blank'>
          <img src="/test2.png">
      </div>
      </mt:If>
    </div>
    <b>>la<>la<<>>la<</b>
  </body>
</html>
""")
    assert dom.at('#screw-up > b').text() == '>la<>la<<>>la<'
    assert [img.attr['src'] for img in dom.find('#screw-up .ewww > a > img')] == ['/test.png', '/test2.png']


def test_broken_br_tag():
    assert DOM('<br< abc abc abc abc abc abc abc abc<p>Test</p>').at('p').text() == 'Test'


def test_modifying_an_xml_document():
    dom = DOM("<?xml version='1.0' encoding='UTF-8'?>\n<XMLTest />\n")
    assert dom.xml is True
    dom.at('XMLTest').replace_content('<Element />')
    element = dom.at('Element')
    assert element.tag == 'Element'
    assert element.xml is True
    element = dom.at('XMLTest').children()[0]
    assert element.tag == 'Element'
    assert element.parent().tag == 'XMLTest'
    assert element.root().xml is True
    dom.replace_content('<XMLTest2 /><XMLTest3 just="works" />')
    assert dom.xml is True
    dom.at('XMLTest2').attr['foo'] = None
    assert str(dom) == '<XMLTest2 foo="foo" /><XMLTest3 just="works" />'


def test_ensure_html_semantics():
    dom = DOM('<?xml version="1.0"?><br><div>Test</div>', xml=False)
    assert dom.xml is False
    assert dom.at('div:root').text() == 'Test'


def test_ensure_xml_semantics():
    assert DOM('<foo />', xml=True).xml is True
    dom = DOM("""<?xml version='1.0' encoding='UTF-8'?>
<script>
  <table>
    <td>
      <tr><thead>foo<thead></tr>
    </td>
    <td>
      <tr><thead>bar<thead></tr>
    </td>
  </table>
</script>
""")
    assert texts(dom.find('table > td > tr > thead')) == ['foo', 'bar']
    assert dom.find('script > table > td > tr > thead')[1].text() == 'bar'
    dom = DOM(
        """
<table>
  <td>
    <tr><thead>foo<thead></tr>
  </td>
  <td>
    <tr><thead>bar<thead></tr>
  </td>
</table>
""",
        xml=True,
    )
    assert texts(dom.find('table > td > tr > thead')) == ['foo', 'bar']


def test_nested_tables():
    dom = DOM("""
<table id="foo">
  <tr>
    <td>
      <table id="bar">
        <tr>
          <td>baz</td>
        </tr>
      </table>
    </td>
  </tr>
</table>
""")
    assert dom.find('#foo > tr > td > #bar > tr >td')[0].text() == 'baz'
    assert dom.find('table > tr > td > table > tr >td')[0].text() == 'baz'


def test_nested_find():
    dom = DOM("""
<c>
  <a>foo</a>
  <b>
    <a>bar</a>
    <c>
      <a>baz</a>
      <d>
        <a>yada</a>
      </d>
    </c>
  </b>
</c>
""")
    assert [a.text() for b in dom.find('b') for a in b.find('a')] == ['bar', 'baz', 'yada']
    assert texts(dom.find('a')) == ['foo', 'bar', 'baz', 'yada']
    assert [a.text() for b in dom.find('b') for a in b.find('c a')] == ['baz', 'yada']
    assert dom.at('b').at('a').text() == 'bar'
    assert dom.at('c > b > a').text() == 'bar'
    assert dom.at('b').at('c > b > a') is None


@pytest.mark.parametrize('xml', [True, False])
def test_attribute_access(xml):
    dom = DOM(
        """
<a id="one">
  <B class="two" test>
    foo
    <c id="three">bar</c>
    <c ID="four">baz</c>
  </B>
</a>
""",
        xml=xml,
    )
    b, id_ = ('B', 'ID') if xml else ('b', 'id')
    assert dom.xml is xml
    assert dom.at('a').attr == {'id': 'one'}
    assert dom.at('a').at(b).text() == '\n    foo\n    \n    \n  '
    assert dom.at(f'a {b}').attr == {'class': 'two', 'test': None}
    assert [(c.text(), c.attr) for c in dom.find(f'a {b} c')] == [('bar', {'id': 'three'}), ('baz', {id_: 'four'})]
    assert [str(c) for c in dom.find(f'a {b} c')] == ['<c id="three">bar</c>', f'<c {id_}="four">baz</c>']
    assert dom.attr == {}
    assert dom.find('#nothing') == []


def test_append_and_prepend_content():
    dom = DOM('<a><b>Test<c /></b></a>')
    dom.at('b').append_content('<d />')
    assert dom.children()[0].tag == 'a'
    assert dom.text(recursive=True) == 'Test'
    assert dom.at('c').parent().tag == 'b'
    assert dom.at('d').parent().tag == 'b'
    dom.at('b').prepend_content('<e>Mojo</e>')
    assert dom.at('e').parent().tag == 'b'
    assert dom.text(recursive=True) == 'MojoTest'


def test_wrap_elements():
    dom = DOM('<a>Test</a>')
    assert dom.wrap('<b></b>').type == 'root'
    assert str(dom) == '<a>Test</a>'
    assert dom.at('a').wrap('<b></b>').type == 'tag'
    assert str(dom) == '<b><a>Test</a></b>'
    dom.at('b').strip()
    assert dom.at('a').wrap('A').tag == 'a'
    assert str(dom) == '<a>Test</a>'
    assert dom.at('a').wrap('<b></b>').tag == 'a'
    assert str(dom) == '<b><a>Test</a></b>'
    assert dom.at('a').wrap('C<c><d>D</d><e>E</e></c>F').parent().tag == 'd'
    assert str(dom) == '<b>C<c><d>D<a>Test</a></d><e>E</e></c>F</b>'


def test_wrap_content():
    dom = DOM('<a>Test</a>')
    assert dom.at('a').wrap_content('A').tag == 'a'
    assert str(dom) == '<a>Test</a>'
    assert dom.wrap_content('<b></b>').type == 'root'
    assert str(dom) == '<b><a>Test</a></b>'
    dom.at('b').strip()
    dom.at('a').tag = 'e:a'
    assert dom.at('a').wrap_content('1<b c="d"></b>').tag == 'e:a'
    assert str(dom) == '<e:a>1<b c="d">Test</b></e:a>'
    assert dom.at('a').wrap_content('C<c><d>D</d><e>E</e></c>F').parent().type == 'root'
    assert str(dom) == '<e:a>C<c><d>D1<b c="d">Test</b></d><e>E</e></c>F</e:a>'


def test_broken_div_in_td():
    html = """
<table>
  <tr>
    <td><div id="A"></td>
    <td><div id="B"></td>
  </tr>
</table>
"""
    dom = DOM(html)
    assert [td.at('div').attr['id'] for td in dom.find('table tr td')] == ['A', 'B']
    assert str(dom) == html.replace('"></td>', '"></div></td>')


def test_form_values():
    dom = DOM("""
<form action="/foo">
  <p>Test</p>
  <input type="text" name="a" value="A" />
  <input type="checkbox" name="q">
  <input type="checkbox" checked name="b" value="B">
  <input type="radio" name="r">
  <input type="radio" checked name="c" value="C">
  <input name="s">
  <input type="checkbox" name="t" value="">
  <input type=text name="u">
  <select multiple name="f">
    <option value="F">G</option>
    <optgroup>
      <option>H</option>
      <option selected>I</option>
      <option selected disabled>V</option>
    </optgroup>
    <option value="J" selected>K</option>
    <optgroup disabled>
      <option selected>I2</option>
    </optgroup>
  </select>
  <select name="n"><option>N</option></select>
  <select multiple name="q"><option>Q</option></select>
  <select name="y" disabled>
    <option selected>Y</option>
  </select>
  <select name="d">
    <option selected>R</option>
    <option selected>D</option>
  </select>
  <textarea name="m">M</textarea>
  <button name="o" value="O">No!</button>
  <input type="submit" name="p" value="P" />
</form>
""")
    assert dom.at('p').val() is None
    assert dom.at('input').val() == 'A'
    assert dom.at('input:checked').val() == 'B'
    assert dom.at('input:checked[type=radio]').val() == 'C'
    assert dom.at('select').val() == ['I', 'J']
    assert dom.at('select option').val() == 'F'
    assert dom.at('select optgroup option:not([selected])').val() == 'H'
    selects = dom.find('select')
    assert selects[1].at('option').val() == 'N'
    assert selects[1].val() is None
    assert selects[2].val() is None
    assert selects[2].at('option').val() == 'Q'
    assert dom.at('select[disabled]').val() == 'Y'
    assert selects[-1].val() == 'D'
    assert selects[-1].at('option').val() == 'R'
    assert dom.at('textarea').val() == 'M'
    assert dom.at('button').val() == 'O'
    assert dom.at('form').find('input')[-1].val() == 'P'
    assert dom.at('input[name=q]').val() == 'on'
    assert dom.at('input[name=r]').val() == 'on'
    assert dom.at('input[name=s]').val() is None
    assert dom.at('input[name=t]').val() == ''
    assert dom.at('input[name=u]').val() is None


def test_whitespace_sensitive_text():
    dom = DOM("""<?xml version="1.0" encoding="UTF-8"?>
<response>
  <entry>
    <id>1286823</id>
    <displayName>Homer Simpson</displayName>
    <addresses>
      <type>home</type>
      <formatted><![CDATA[742 Evergreen Terrace
Springfield, VT 12345 USA]]></formatted>
    </addresses>
  </entry>
  <entry>
    <id>1286822</id>
    <displayName>Marge Simpson</displayName>
    <addresses>
      <type>home</type>
      <formatted>742 Evergreen Terrace
Springfield, VT 12345 USA</formatted>
    </addresses>
  </entry>
</response>
""")
    entries = dom.find('entry')
    assert [e.at('displayName').text() for e in entries] == ['Homer Simpson', 'Marge Simpson']
    assert [e.at('id').text() for e in entries] == ['1286823', '1286822']
    for entry in entries:
        assert entry.at('addresses').children('type')[0].text() == 'home'
        assert entry.at('addresses formatted').text() == '742 Evergreen Terrace\nSpringfield, VT 12345 USA'


def test_find_attribute_with_hyphen_in_name_and_value():
    dom = DOM('<html>\n  <head><meta http-equiv="content-type" content="text/html"></head>\n</html>\n')
    for selector in ['[http-equiv]', '[http-equiv="content-type"]', '[http-equiv^="content-"]',
                     'head > [http-equiv$="-type"]']:  # fmt: skip
        assert [e.attr['content'] for e in dom.find(selector)] == ['text/html']


def test_find_0_attribute_value():
    dom = DOM('<a accesskey="0">Zero</a>\n<a accesskey="1">O&gTn&gte</a>\n')
    assert texts(dom.find('a[accesskey]')) == ['Zero', 'O&gTn>e']
    for op in ['=', '^=', '$=', '~=', '*=', '|=']:
        assert texts(dom.find(f'a[accesskey{op}0]')) == ['Zero']
        assert texts(dom.find(f'a[accesskey{op}1]')) == ['O&gTn>e']
    assert dom.at('a[accesskey*="."]') is None


def test_empty_attribute_value():
    dom = DOM('<foo bar=>\n  test\n</foo>\n<bar>after</bar>\n')
    assert dom.at('foo').attr == {'bar': ''}
    assert str(dom) == '<foo bar="">\n  test\n</foo>\n<bar>after</bar>\n'
    assert dom.at('foo').text() == '\n  test\n'
    assert dom.at('bar').text() == 'after'
    assert [node.type for node in dom.child_nodes()] == ['tag', 'text', 'tag', 'text']
    dom = DOM('<a b="" c d=x />', xml=True)
    assert dom.at('a').attr == {'b': '', 'c': None, 'd': 'x'}
    assert str(dom) == '<a b="" c="c" d="x" />'
    assert dom.at('[b=""]') is not None
    assert dom.at('[c=""]') is None
    assert dom.at('[c]') is not None


@pytest.mark.parametrize(
    ('selector', 'expected'),
    [
        ('.foo', 'A,B'),
        ('.FOO', 'C'),
        ('[class=foo]', 'A'),
        ('[class=foo s]', 'A'),
        ('[class=foo S]', 'A'),
        ('[class=foo i]', 'A,C'),
        ('[class="foo" i]', 'A,C'),
        ('[class="foo" I]', 'A,C'),
        ('[class="foo bar"]', ''),
        ('[class="foo bar s"]', ''),
        ('[class="foo bar S"]', ''),
        ('[class="foo bar" i]', 'B'),
        ('[class~=foo]', 'A,B'),
        ('[class~=foo s]', 'A,B'),
        ('[class~=foo i]', 'A,B,C'),
        ('[class*=f]', 'A,B,D'),
        ('[class*=f s]', 'A,B,D'),
        ('[class*=f i]', 'A,B,C,D'),
        ('[class^=F]', 'C'),
        ('[class^=F S]', 'C'),
        ('[class^=F i]', 'A,B,C,D'),
        ('[class^=F I]', 'A,B,C,D'),
        ('[class$=O]', 'C'),
        ('[class$=O i]', 'A,C'),
        ('[class|=foo]', 'A,D'),
        ('[class|=foo i]', 'A,C,D'),
    ],
)
def test_case_insensitive_attribute_values(selector, expected):
    dom = DOM('<p class="foo">A</p>\n<p class="foo bAr">B</p>\n<p class="FOO">C</p>\n<p class="foo-bar">D</p>\n')
    assert ','.join(texts(dom.find(selector))) == expected


def test_nested_description_lists():
    dom = DOM("""
<dl>
  <dt>A</dt>
  <DD>
    <dl>
      <dt>B
      <dd>C
    </dl>
  </dd>
</dl>
""")
    assert dom.find('dl > dd > dl > dt')[0].text() == 'B\n      '
    assert dom.find('dl > dd > dl > dd')[0].text() == 'C\n    '
    assert dom.find('dl > dt')[0].text() == 'A'


def test_nested_lists():
    dom = DOM("""
<div>
  <ul>
    <li>
      A
      <ul>
        <li>B</li>
        C
      </ul>
    </li>
  </ul>
</div>
""")
    assert texts(dom.find('div > ul > li')) == ['\n      A\n      \n    ']
    assert texts(dom.find('div > ul li')) == ['\n      A\n      \n    ', 'B']
    assert texts(dom.find('div > ul ul')) == ['\n        \n        C\n      ']


def test_unusual_order():
    dom = DOM('<a href="http://example.com" id="foo" class="bar">Ok!</a>')
    for selector in ['a:not([href$=foo])[href^=h]', 'a[href^=h]#foo.bar', 'a[href^=h]#foo:not(b)',
                     '[href^=h].bar:not(b)[href$=m]#foo', ':not(b)#foo#foo', ':not([href^=h]#foo#bar)']:  # fmt: skip
        assert dom.at(selector).text() == 'Ok!', selector
    for selector in ['a:not([href$=example.com])[href^=h]', 'a[href^=h]#foo.baz', 'a[href^=h]#foo:not(a)',
                     '[href^=h].bar:not(b)[href$=m]#bar', ':not(b)#foo#bar', ':not([href^=h]#foo#foo)']:  # fmt: skip
        assert dom.at(selector) is None, selector


def test_slash_between_attributes():
    dom = DOM('<input /type=checkbox / value="/a/" checked/><br/>')
    assert dom.at('input').attr == {'type': 'checkbox', 'value': '/a/', 'checked': None}
    assert str(dom) == '<input type="checkbox" value="/a/" checked><br>'


def test_dot_and_hash_in_class_and_id_attributes():
    dom = DOM('<p class="a#b.c">A</p><p id="a#b.c">B</p>')
    assert dom.at('p.a\\#b\\.c').text() == 'A'
    assert dom.at(':not(p.a\\#b\\.c)').text() == 'B'
    assert dom.at('p#a\\#b\\.c').text() == 'B'
    assert dom.at(':not(p#a\\#b\\.c)').text() == 'A'


def test_extra_whitespace():
    dom = DOM('< span>a< /span><b >b</b><span >c</ span>')
    assert dom.at('b').text() == 'b'
    assert dom.at('b + span').text() == 'c'
    assert str(dom) == '&lt; span&gt;a&lt; /span&gt;<b>b</b><span>c</span>'


def test_selectors_with_leading_and_trailing_whitespace():
    dom = DOM('<div id=foo><b>works</b></div>')
    assert dom.at(' div   b ').text() == 'works'
    assert dom.at('  :not(  #foo  )  ').text() == 'works'


def test_zero():
    dom = DOM('0')
    assert str(dom) == '0'
    dom.append_content('☃')
    assert str(dom) == '0☃'
    for markup in ['<!DOCTYPE 0>', '<!--0-->', '<![CDATA[0]]>', '<?0?>']:
        assert str(DOM(markup)) == markup


def test_not_self_closing():
    dom = DOM('<div />< div ><pre />test</div >123')
    assert dom.at('div > pre').text() == 'test'
    assert str(dom) == '<div>&lt; div &gt;<pre>test</pre></div>123'
    dom = DOM('<p /><svg><circle /><circle /></svg>')
    assert len(dom.find('p > svg > circle')) == 2
    assert str(dom) == '<p><svg><circle></circle><circle></circle></svg></p>'


def test_auto_close():
    assert str(DOM('<p><div />')) == '<p></p><div></div>'
    assert str(DOM('<p><math>')) == '<p><math></math></p>'


@pytest.mark.parametrize(
    ('markup', 'text', 'result'),
    [
        ('<title> <p>test&lt;</title>', ' <p>test<', '<title> &lt;p&gt;test&lt;</title>'),
        (
            '<title>&lt;/title&gt;&lt;img src=x onerror=alert(1)&gt;</title>',
            '</title><img src=x onerror=alert(1)>',
            '<title>&lt;/title&gt;&lt;img src=x onerror=alert(1)&gt;</title>',
        ),
        ('<textarea id="a"> <p>test&lt;</textarea>', ' <p>test<', '<textarea id="a"> &lt;p&gt;test&lt;</textarea>'),
        (
            '<textarea>&lt;/textarea&gt;&lt;script&gt;alert(1)&lt;/script&gt;</textarea>',
            '</textarea><script>alert(1)</script>',
            '<textarea>&lt;/textarea&gt;&lt;script&gt;alert(1)&lt;/script&gt;</textarea>',
        ),
    ],
)
def test_rcdata_elements(markup, text, result):
    dom = DOM(markup)
    assert dom.child_nodes()[0].text() == text
    assert str(dom) == result


def test_markup_declarations_end_at_first_gt_details():
    dom = DOM('<![CDATA[><img src=x onerror=alert(1)>]]>')
    assert (dom.child_nodes()[0].type, dom.child_nodes()[0].content()) == ('cdata', '')
    assert dom.child_nodes()[2].content() == ']]>'
    assert DOM('<?><img src=x onerror=alert(1)>?>').child_nodes()[0].type == 'pi'
    dom = DOM('<!DOCTYPE html [><img src=x onerror=alert(1)>]>')
    assert (dom.child_nodes()[0].type, dom.child_nodes()[0].content()) == ('doctype', 'html [')
    assert dom.at('img').attr['onerror'] == 'alert(1)'
    dom = DOM('<p><![CDATA[1 < 2]]><?php echo 1?></p>')
    assert [node.content() for node in dom.at('p').child_nodes()] == ['1 < 2', 'php echo 1']
    dom = DOM('<svg><script><![CDATA[ if (a > b) {} ]]></script></svg>')
    cdata = dom.at('script').child_nodes()[0]
    assert (cdata.type, cdata.content()) == ('cdata', ' if (a > b) {} ')
    dom = DOM('<svg><style><img src=x onerror=alert(1)></style></svg>')
    for img in dom.find('img'):
        img.remove()
    assert str(dom) == '<svg><style></style></svg>'


def test_raw_text_end_tags_details():
    dom = DOM('<style></style/><img src=x onerror=alert(1)></style>')
    for img in dom.find('img'):
        img.remove()
    assert str(dom) == '<style></style>'
    assert DOM('<script>1</script/><img src=x onerror=alert(1)></script>').at('img').attr['onerror'] == 'alert(1)'
    assert DOM('<style>a</style foo="bar">b').at('style').text() == 'a'
    assert DOM('<title>a</title/>b').at('title').text() == 'a'


def test_raw_text_moved_out_of_style_and_script():
    dom = DOM('<p><style><img src=x onerror=alert(1)></style></p>')
    for element in dom.find(':not(p)'):
        element.strip()
    assert str(dom) == '<p>&lt;img src=x onerror=alert(1)&gt;</p>'
    assert dom.at('p').child_nodes()[0].type == 'text'

    dom = DOM('<div><script><b>test</b></script></div>')
    dom.at('div').append_content(dom.at('script').child_nodes()[0])
    assert str(dom) == '<div><script><b>test</b></script>&lt;b&gt;test&lt;/b&gt;</div>'

    dom = DOM('<div><script><b>test</b></script></div>')
    dom.at('div').prepend_content(dom.at('script').child_nodes()[0])
    dom.at('script').append(dom.at('script').child_nodes()[0])
    assert str(dom) == '<div>&lt;b&gt;test&lt;/b&gt;<script><b>test</b></script>&lt;b&gt;test&lt;/b&gt;</div>'

    dom = DOM('<script><b>test</b></script>')
    dom.at('script').child_nodes()[0].wrap('<i></i>')
    assert str(dom) == '<script><i>&lt;b&gt;test&lt;/b&gt;</i></script>'

    dom = DOM('<script></script>')
    dom.at('script').append_content(DOM('<style>a < b</style>').at('style').child_nodes()[0])
    assert str(dom) == '<script>a < b</script>'


def test_only_a_leading_xml_declaration_enables_xml_mode():
    for markup in [
        '<p>x</p><?php echo "xml"?><SCRIPT>alert(1)</SCRIPT>',
        '<?xml-stylesheet href="test.xsl"?><SCRIPT>alert(1)</SCRIPT>',
        '<p>x</p><?xml version="1.0"?><SCRIPT>alert(1)</SCRIPT>',
    ]:
        dom = DOM(markup)
        assert dom.xml is False
        assert len(dom.find('script')) == 1
    assert DOM('<?xml version="1.0"?><Foo/>').xml is True
    assert DOM('\n  <?xml version="1.0"?><Foo/>').xml is True
    assert DOM('﻿<?xml version="1.0"?><Foo/>').xml is True
    assert DOM('<?xml?><Foo/>').xml is True
    assert DOM('<?xml version="1.0"?><Foo/>', xml=False).xml is False


def test_comments_details():
    dom = DOM('<!-- HTML5 -->\n<!-- bad idea -- HTML5 -->\n')
    comments = [node.content() for node in dom.child_nodes() if node.type == 'comment']
    assert comments == [' HTML5 ', ' bad idea -- HTML5 ']
    dom = DOM('<!-- a > -- > b <blink>c</blink> -->')
    assert dom.at('blink') is None
    assert dom.child_nodes()[0].content() == ' a > -- > b <blink>c</blink> '
    for markup in ['<!-->', '<!--->', '<!-- --!>']:
        assert DOM(f'<!DOCTYPE html>\n{markup} <p>OK</p> <!-- -->').at('p').text() == 'OK'


def test_huge_number_of_attributes():
    assert DOM('<div ' + 'a=b ' * 32768 + '>Test</div>').at('div[a=b]').text() == 'Test'


def test_huge_number_of_nested_tags():
    huge = '<a>' * 100 + 'works' + '</a>' * 100
    dom = DOM(huge)
    assert dom.text(recursive=True) == 'works'
    assert str(dom) == huge


def test_namespace_aliases():
    dom = DOM('<tag xmlns:myns="coolns">\n  <this>foo</this>\n  <myns:this>bar</myns:this>\n</tag>\n', xml=True)
    ns = {'cool': 'coolns'}
    assert texts(dom.find('cool|this', ns)) == ['bar']
    assert texts(dom.find('cool|*', ns)) == ['bar']
    assert texts(dom.find('|this', ns)) == ['foo']
    assert texts(dom.find('*|this', ns)) == ['foo', 'bar']
    assert dom.at('foo|*') is None
    assert DOM('<x:tag xmlns:x="ns" foo="bar" />', xml=True).at('ns|tag', {'ns': 'ns'}).attr['foo'] == 'bar'
    assert DOM('<foo xmlns=""><bar /></foo>', xml=True).at('|bar') is not None


def test_nested_namespaces():
    dom = DOM(
        """
<foo xmlns="ns:foo">
  <tag val="1" />
  <bar xmlns="ns:bar">
    <tag val="2" />
    <baz />
    <yada hreflang="en-US">YADA</yada>
  </bar>
</foo>
""",
        xml=True,
    )
    ns = {'foons': 'ns:foo', 'barns': 'ns:bar'}
    for selector in [
        'foons|foo', 'foons|foo:not(barns|*)', 'foo:not(|foo)', 'foons|foo:root', 'foo:is(:root, foons|*)',
        'foons|tag[val="1"]', 'foons|tag[val="1"]:empty', 'foo > foons|tag[val="1"]',
        'foons|foo > foons|tag[val="1"]', 'foo foons|tag[val="1"]', 'foons|foo foons|tag[val="1"]', 'barns|bar',
        'barns|bar:not(foons|*)', 'bar:not(|bar)', 'bar:is(barns|*)', 'barns|bar:not(:root)',
        'bar:is(barns|*, :not(:root))', 'foons|foo barns|bar', 'barns|tag[val="2"]', 'barns|tag[val="2"]:empty',
        'bar > barns|tag[val="2"]', 'barns|bar > barns|tag[val="2"]', 'bar barns|tag[val="2"]',
        'barns|bar barns|tag[val="2"]', 'foons|foo barns|bar baz', 'foons|foo barns|bar barns|baz',
        'foons|foo barns|bar barns|tag[val="2"] + baz', 'foons|foo barns|bar barns|tag[val="2"] + barns|baz',
        'foons|foo barns|bar barns|tag[val="2"] ~ baz', 'foons|foo barns|bar barns|tag[val="2"] ~ barns|baz'
    ]:  # fmt: skip
        assert dom.at(selector, ns) is not None, selector
    for selector in ['foons|foo:not(:root)', 'barns|bar:root', 'foons|bar', 'foons|baz',
                     'barns|bar [hreflang|=en-US-yada]', 'barns|bar [hreflang|=e]']:  # fmt: skip
        assert dom.at(selector, ns) is None, selector
    assert dom.at('foons|tag', ns).attr['val'] == '1'
    assert dom.at('foons|tag:empty', ns).attr['val'] == '1'
    assert dom.at('barns|tag', ns).attr['val'] == '2'
    assert dom.at('barns|tag:empty', ns).attr['val'] == '2'
    assert dom.at('baz').matches('barns|*', ns) is True
    assert dom.at('barns|bar [hreflang|=en]', ns).text() == 'YADA'
    assert dom.at('barns|bar [hreflang|=en-US]', ns).text() == 'YADA'


@pytest.mark.parametrize(
    ('markup', 'selector', 'expected'),
    [
        (
            '<select>\n      <option>A\n      <option>B\n    </select>',
            'body > select > option',
            ['A\n      ', 'B\n    '],
        ),
        (
            '<select>\n      <optgroup>\n        <option>A\n        <option>B\n    </select>',
            'body > select > optgroup > option',
            ['A\n        ', 'B\n    '],
        ),
        ('<ul>\n      <li>A\n      <li>B\n    </ul>', 'body > ul > li', ['A\n      ', 'B\n    ']),
        ('<dl>\n      <dd>A\n      <dd>B\n    </dl>', 'body > dl > dd', ['A\n      ', 'B\n    ']),
        ('<ruby>\n      <rp>A\n      <rt>B\n    </ruby>', 'body > ruby > *', ['A\n      ', 'B\n    ']),
        ('<ruby>\n      <rt>A\n      <rp>B\n    </ruby>', 'body > ruby > *', ['A\n      ', 'B\n    ']),
    ],
)
def test_no_more_content(markup, selector, expected):
    dom = DOM(f'  <body>\n    {markup}\n    <textarea>C</textarea>\n  </body>\n')
    assert texts(dom.find(selector)) == expected
    assert dom.at('body > textarea').text() == 'C'


def test_exclude_script_and_style_from_text_extraction():
    dom = DOM("""
  <html>
    <head>
      <title>Hello</title>
      <script>123</script>
      <style>456</style>
    </head>
    <body>
      <script>123</script>
      <div>Mojo!</div>
      <style>456</style>
    </body>
  <html>
""")
    text = dom.at('html').text(recursive=True)
    assert 'Hello' in text and 'Mojo!' in text
    assert '123' not in text and '456' not in text
    assert dom.at('script').text() == '123'
    assert dom.at('style').text() == '456'

    dom = DOM("""<?xml version="1.0" encoding="UTF-8"?>
  <foo>
    <title>Hello</title>
    <script>123</script>
    <style>456</style>
   </foo>
""")
    assert ' '.join(dom.at('foo').text(recursive=True).split()) == 'Hello 123 456'
    assert dom.at('script').text() == '123'
    assert dom.at('style').text() == '456'


def test_reusing_fragments():
    fragment = DOM('<a><b>C</b></a>')

    def twice(method, selector, result, other_selector=None):
        dom = DOM('<div></div>')
        getattr(dom.at(selector), method)(fragment)
        getattr(dom.at(other_selector or selector), method)(fragment)
        assert str(dom) == result
        assert str(fragment) == '<a><b>C</b></a>'

    twice('append', 'div', '<div></div><a><b>C</b></a><a><b>C</b></a>')
    twice('append_content', 'div', '<div><a><b>C</b></a><a><b>C</b></a></div>')
    twice('replace_content', 'div', '<div><a><a><b>C</b></a></a></div>', 'div a')
    twice('prepend', 'div', '<a><b>C</b></a><a><b>C</b></a><div></div>')
    twice('prepend_content', 'div', '<div><a><b>C</b></a><a><b>C</b></a></div>')
    twice('replace', 'div', '<a><a><b>C</b></a></a>', 'b')
    twice('wrap', 'div', '<a><a><b>C<b>C<div></div></b></b></a></a>', 'b')
    twice('wrap_content', 'div', '<div><a><b><a><b>CC</b></a></b></a></div>', 'b')


def test_generate_tags():
    assert str(DOM.new_tag('br')) == '<br>'
    assert str(DOM.new_tag('div')) == '<div></div>'
    assert str(DOM.new_tag('div', id='foo', hidden=True)) == '<div id="foo" hidden></div>'
    assert str(DOM.new_tag('div', 'safe & content')) == '<div>safe &amp; content</div>'
    assert str(DOM.new_tag('div', 'safe & content', id='foo')) == '<div id="foo">safe &amp; content</div>'
    assert str(DOM.new_tag('div', 'safe & content', id='foo', data={'foo': 0, 'Bar': 'test'})) == (
        '<div id="foo" data-foo="0" data-bar="test">safe &amp; content</div>'
    )
    assert str(DOM.new_tag('div', Markup('unsafe & content'))) == '<div>unsafe & content</div>'
    assert str(DOM.new_tag('div', Markup('unsafe & content'), id='foo')) == '<div id="foo">unsafe & content</div>'
    dom = DOM('<div>Test</div>')
    br = DOM.new_tag('br')
    dom.at('div').append_content(br).append_content(br)
    assert str(dom) == '<div>Test<br><br></div>'


def test_generate_selector():
    dom = DOM("""
<html>
  <head>
    <title>Test</title>
  </head>
  <body>
    <p id="a">A</p>
    <p id="b">B</p>
    <p id="c">C</p>
    <p id="d">D</p>
  </body>
<html>
""")
    assert dom.selector() is None
    assert dom.at('#a').child_nodes()[0].selector() is None
    for index, id_ in enumerate('abcd', 1):
        selector = f'html:nth-child(1) > body:nth-child(2) > p:nth-child({index})'
        assert dom.at(f'#{id_}').selector() == selector
        assert dom.at(selector).text() == id_.upper()
    selector = 'html:nth-child(1) > head:nth-child(1) > title:nth-child(1)'
    assert dom.at('title').selector() == selector
    assert dom.at(selector).text() == 'Test'
    assert dom.at('html').selector() == 'html:nth-child(1)'


def test_reusing_partial_dom_trees():
    dom = DOM('<div><b>Test</b></div>')
    b = dom.at('b')
    assert b is not None
    assert str(dom.at('div').prepend(b).root()) == '<b>Test</b><div><b>Test</b></div>'


def test_real_world_table_with_optional_elements():
    dom = DOM("""<!DOCTYPE html>
<html lang="en">
  <body>
    <table class="table table-striped">
      <thead>
        <tr>
          <th>key</th>
          <th>secret</th>
          <th>expires</th>
          <th>action</th>
      </thead>
      <tbody>
        <tr id="api_key_4">
          <td class="key">PERCIVALKEY01</td>
          <td class="secret">PERCIVALSECRET01</td>
          <td class="expiration">2020-06-18 11:12:03 +0000</td>
        <tr id="api_key_5">
          <td class="key">PERCIVALKEY02</td>
          <td class="secret">PERCIVALSECRET02</td>
          <td class="expiration">never</td>
      </tbody>
    </table>
  </body>
</html>
""")
    assert dom.at('thead tr th').text() == 'key'
    assert dom.at('#api_key_4 .key').text() == 'PERCIVALKEY01'
    assert dom.at('#api_key_4 .secret').text() == 'PERCIVALSECRET01'
    assert dom.at('#api_key_4 .expiration').text() == '2020-06-18 11:12:03 +0000'
    assert dom.at('#api_key_5 .expiration').text() == 'never'


def test_root_pseudo_class():
    dom = DOM('<html><head></head><body><div><div>x</div></div></body></html>')
    assert dom.find('body > :first-child > :first-child')[0].text() == 'x'
    assert dom.at(':scope:first-child') is None


def test_runaway_lt_in_table():
    dom = DOM("""
    <table>
      <tr>
        <td>
          <div class="test" data-id="123" data-score="3">works</div>
          TEST 123<br />
          Test  12-34-5 test  >= 75% and < 85%  test<br />
          Test  12-34-5  -test foo >= 5% and < 30% test<br />
          Test  12-23-4 n/a >=13% and = 1% and < 5% test tset<br />
          Test  12-34-5  test >= 1% and < 5%   foo, bar, baz<br />
          Test foo, bar, baz  123-456-78  test < 1%  foo, bar, baz yada, foo, bar and baz, yada
        </td>
      </tr>
    </table>
""")
    assert dom.at('.test').text() == 'works'


def test_unclosed_markup_declarations_and_rcdata_elements():
    dom = DOM('<p><!-- a <p><!-- b <![CDATA[ c <? d <![CDATA[ e <? f')
    assert len(dom.find('p')) == 2
    assert dom.text(recursive=True) == '<!-- a <!-- b <![CDATA[ c <? d <![CDATA[ e <? f'
    dom = DOM('<div><textarea>a<p><textarea>b</div><p><!--c-->')
    assert texts(dom.find('textarea')) == ['a', 'b']
    assert len(dom.find('p')) == 2


def test_stray_equals_after_tag_name():
    dom = DOM('<div ="x"><img ="foo" src="bar"></div =y><p ="">a</p>')
    assert dom.at('img').attr['src'] == 'bar'
    assert len(dom.at('div').children()) == 1
    assert dom.at('p').text() == 'a'
    assert str(dom) == '<div "x"><img "foo" src="bar"></div><p "">a</p>'


def test_runaway_lt_in_what_looks_like_an_attribute_value():
    dom = DOM('<a&amp;=<b x="1">test</b>')
    assert dom.at('b').text() == 'test'
    assert str(dom) == '&lt;a&amp;=<b x="1">test</b>'


def test_lt_followed_by_space_is_not_a_tag_opener():
    assert DOM('if a < script then="<!--"> </script> <p>FAIL</p>-->').find('script, p') == []
    dom = DOM('a < b')
    assert str(dom) == 'a &lt; b'
    assert dom.find('*') == []
    dom = DOM('a < b <p>ok</p>')
    assert [e.tag for e in dom.find('*')] == ['p']
    assert dom.at('p').text() == 'ok'


@pytest.mark.parametrize(
    ('markup', 'text', 'result'),
    [
        ('<Foo><1a>foo</1a></Foo>', '<1a>foo</1a>', '<Foo>&lt;1a&gt;foo&lt;/1a&gt;</Foo>'),
        ('<Foo><.a>foo</.a></Foo>', '<.a>foo</.a>', '<Foo>&lt;.a&gt;foo&lt;/.a&gt;</Foo>'),
        ('<Foo><.>foo</.></Foo>', '<.>foo</.>', '<Foo>&lt;.&gt;foo&lt;/.&gt;</Foo>'),
        ('<Foo><-a>foo</-a></Foo>', '<-a>foo</-a>', '<Foo>&lt;-a&gt;foo&lt;/-a&gt;</Foo>'),
        ('<Foo><a .b -c 1>foo</a></Foo>', '<a .b -c 1>foo', '<Foo>&lt;a .b -c 1&gt;foo</Foo>'),
    ],
)
def test_xml_name_characters(markup, text, result):
    dom = DOM(markup, xml=True)
    assert dom.at('Foo').text() == text
    assert str(dom) == result


@pytest.mark.parametrize(
    'markup',
    ['<Foo><a1>foo</a1></Foo>', '<😄 😄="😄">foo</😄>', '<こんにちは こんにちは="こんにちは">foo</こんにちは>'],
)
def test_xml_name_characters_roundtrip(markup):
    dom = DOM(markup, xml=True)
    assert dom.descendant_nodes()[-1].content() == 'foo'
    assert str(dom) == markup


def test_script_end_tags():
    dom = DOM("""
    <!DOCTYPE html>
    <h1>Welcome to HTML</h1>
    <script>
        console.log('< /script> is safe');
        /* <div>XXX this is not a div element</div> */
    </script>
""")
    assert re.search(r'console\.log.+< /script>.+this is not a div element', dom.at('script').text(), re.DOTALL)

    dom = DOM("""
    <!DOCTYPE html>
    <h1>Welcome to HTML</h1>
    <script>
        console.log('this is a script element and should be executed');
    // </script asdf> <p>
        console.log('this is not a script');
        // <span data-wtf="</script>">:-)</span>
""")
    assert re.search(r'console\.log.+executed.+//', dom.at('script').text(), re.DOTALL)
    assert re.search(r'console\.log.+this is not a script', dom.at('p').text(), re.DOTALL)
    assert dom.at('span').text() == ':-)'

    dom = DOM("""
    <!DOCTYPE html>
    <h1>Welcome to HTML</h1>
    <div>
      <script> console.log('</scriptxyz is safe'); </script>
    </div>
""")
    assert re.search(r'console\.log.+scriptxyz is safe', dom.at('script').text(), re.DOTALL)
    assert dom.at('div').text().isspace()


def test_descendant_combinator_chain_with_non_matching_selector():
    dom = DOM('<div> ' * 100 + '</div> ' * 100)
    assert dom.find('#gobbledygook * * * *') == []
    assert dom.at('#gobbledygook * * * *') is None
    assert dom.find('* * * * #gobbledygook') == []
    assert dom.at('* * * * #gobbledygook') is None
    assert DOM('<div id="x"><a><b><c><d>ok</d></c></b></a></div>').at('#x * * * *').text() == 'ok'


def test_first_match_without_combinators():
    dom = DOM('<div><p id="a">A</p><span><b class="x">B</b></span></div><p class="x">C</p>')
    assert dom.at('b, p').text() == 'A'
    assert dom.at('.x').text() == 'B'
    assert dom.at('span').at('b.x, p').text() == 'B'
    assert dom.at('div').at('p.x') is None
    assert dom.at('i') is None


def test_unknown_css_selector():
    dom = DOM('<html><head></head><body><div><div>x</div></div></body></html>')
    with pytest.raises(ValueError, match=r'Unknown CSS selector: div\['):
        dom.at('div[')
    with pytest.raises(ValueError, match=r'Unknown CSS selector: p\['):
        dom.find('p[')


@pytest.mark.parametrize('opener', ['<!--', '<![CDATA[', '<?', '<textarea>', '<style>'])
def test_many_unclosed_markup_declarations_and_raw_text_elements(opener):
    # Would take many seconds if every opener had to scan to the end of the input again
    assert DOM(f'{opener}a' * 20000).descendant_nodes()


def test_deeply_nested_tags():
    deep = '<a>' * 500 + 'works' + '</a>' * 500
    assert str(DOM(deep)) == deep

    # Trees built with the API can be deeper than the parser allows, serializing them needs no recursion
    dom = DOM('<a>' * 500 + '</a>' * 500)
    for _ in range(19):
        dom.find('a')[-1].append_content(DOM('<a>' * 500 + '</a>' * 500))
    dom.find('a')[-1].append_content('works')
    huge = '<a>' * 10000 + 'works' + '</a>' * 10000
    assert str(dom) == huge
    copy = DOM('<p></p>')
    copy.at('p').append_content(dom)
    assert str(copy) == f'<p>{huge}</p>'


def test_nesting_depth_is_capped():
    # Deeper elements become siblings like in browsers, so hostile markup cannot make parsing quadratic
    for markup, xml in [('<span>' * 20000 + '</x>' * 20000, False), ('<a>' * 20000, True)]:
        dom = DOM(markup, xml=xml)
        elements = dom.find('span, a')
        assert len(elements) == 20000
        assert max(len(element.ancestors()) for element in elements[:600]) == 511
        assert len(elements[-1].ancestors()) == 511

    dom = DOM('<b><div>' + '<span>' * 20000 + '</b>' * 20000 + '<title>x</title>' * 100 + '<li>' * 100)
    assert len(dom.find('span')) == 20000
    assert len(dom.find('title')) == 100


def test_void_elements_with_content():
    dom = DOM('<br>')
    dom.at('br').append_content('x')
    assert str(dom) == '<br>x</br>'


def test_markup_ends_at_first_gt_in_html():
    dom = DOM('<!DOCTYPE foo bar><p>a<?php echo 1>b<![CDATA[ c >d<!DOCTYPE a [ b>e</p>')
    types = ['doctype', 'tag', 'text', 'pi', 'text', 'cdata', 'text', 'doctype', 'text']
    assert [node.type for node in dom.descendant_nodes()] == types
    assert str(dom) == '<!DOCTYPE foo bar><p>a<?php echo 1?>b<![CDATA[ c ]]>d<!DOCTYPE a [ b>e</p>'

    # Foreign content
    dom = DOM('<svg><![CDATA[a>b]]></svg><![CDATA[a>b]]>')
    assert dom.at('svg').text() == 'a>b'
    assert str(dom) == '<svg><![CDATA[a>b]]></svg><![CDATA[a]]>b]]&gt;'


def test_doctype_with_internal_subset():
    dom = DOM('<?xml version="1.0"?><!DOCTYPE a [ <!ENTITY b "[c]"> ]><a>d</a>')
    assert dom.at('a').text() == 'd'
    assert dom.child_nodes()[1].content() == 'a [ <!ENTITY b "[c]"> ]'
    dom = DOM('<?xml version="1.0"?><!DOCTYPE a []><a>d<b>]></b></a>')
    assert dom.at('a > b').text() == ']>'
    assert dom.child_nodes()[1].content() == 'a []'


def test_tags_in_attributes_of_incomplete_tags():
    dom = DOM('<a b=<a b=<a b=x 1<p c=<i d="e">f</p>')
    assert str(dom) == '&lt;a b=&lt;a b=&lt;a b=x 1<p c="&lt;i" d="e">f</p>'
    dom = DOM('<a b="<p>c</p>" 1 <a b="<i>d</i>" 1')
    assert str(dom) == '&lt;a b=&quot;<p>c</p>&quot; 1 &lt;a b=&quot;<i>d</i>&quot; 1'


def test_optional_end_tags_and_scopes():
    dom = DOM('<table><tr><td>a<svg><tr><b>c<tr>d<svg><b><tr>e')
    expected = '<table><tr><td>a<svg><tr><b>c</b></tr><tr>d<svg><b><tr>e</tr></b></svg></tr></svg></td></tr></table>'
    assert str(dom) == expected
    dom = DOM('<ruby><rt>a<ruby>b<rt>c</ruby><rt>d</ruby>')
    assert str(dom) == '<ruby><rt>a<ruby>b<rt>c</rt></ruby></rt><rt>d</rt></ruby>'


def _ids(elements):
    return ' '.join(element.attr['id'] for element in elements)


COMBINATORS = """
<main>
  <div id="a"><p id="b"><i id="c">C</i></p><p id="d">D</p><b id="e">E</b><p id="f">F</p></div>
  <div id="g"><div id="h"><p id="i"><b id="j">J</b><i id="k">K</i></p></div><i id="l">L</i></div>
</main>
"""


@pytest.mark.parametrize(
    ('selector', 'ids'),
    [
        ('p:not(div div p)', 'b d f'),
        ('p:is(div > p)', 'b d f i'),
        ('p:not(p ~ p)', 'b i'),
        ('p:is(b ~ p)', 'f'),
        ('p:is(b + p)', 'f'),
        ('p:not(p + b ~ p)', 'b d i'),
        ('i:is(div p > i)', 'c k'),
        ('div:has(i)', 'a g h'),
        ('div:has(> i)', 'g'),
        ('div:has(p b, > b)', 'a g h'),
        ('div:has(p > b + i)', 'g h'),
        ('p:has(~ b)', 'b d'),
        ('p:has(+ b)', 'd'),
        ('p:has(~ p ~ b)', 'b'),
        ('div:has(p:not(#a p))', 'g h'),
        ('div:has(u)', ''),
        # The element itself does not count
        ('p:has(* i)', ''),
        ('div:has(div p)', 'g'),
    ],
)
def test_combinators_in_pseudo_classes(selector, ids):
    assert _ids(DOM(COMBINATORS).find(selector)) == ids


def test_combinators_outside_of_element():
    dom = DOM(COMBINATORS)
    assert _ids(dom.at('#a').find('p:not(main p)')) == ''
    assert _ids(dom.at('#a').find('p:is(main > * p)')) == 'b d f'
    assert _ids(dom.at('#a').children('b ~ p')) == 'f'
    assert _ids(dom.at('#f').preceding('p + p')) == 'd'
    assert _ids(dom.at('#b').following('p ~ p')) == 'd f'
    assert _ids(dom.at('#j').ancestors('div div')) == 'h'


@pytest.mark.parametrize(
    ('scope', 'selector', 'ids'),
    [
        ('#a', 'p:has(> i)', 'b'),
        ('#a', '> p:has(> i)', 'b'),
        ('#a', 'p:not(:has(> i))', 'd'),
        ('#e', 'p:has(:scope > i)', 'f'),
        (':root', '+ div:has(p:has(> i))', 'e'),
        ('#a', '~ div i', 'g'),
        ('#b', '+ p, > i', 'c d'),
        ('#d', '+ p', ''),
        ('#a', '> p:not(+ p)', 'b d'),
    ],
)
def test_relative_selectors(scope, selector, ids):
    dom = DOM(
        '<div id="a"><p id="b"><i id="c"></i></p><p id="d"></p></div><div id="e"><p id="f"><i id="g"></i></p></div>'
    )
    assert _ids(dom.at(scope).find(selector)) == ids


def test_combinators_in_deeply_nested_elements():
    # Deeper than the recursion limit
    dom = DOM('<b></b>')
    for _ in range(2000):
        dom.at('b').wrap('<b></b>')
    assert len(dom.find('b:has(b b)')) == 1999
    assert len(dom.find('b:has(b u)')) == 0
    assert len(dom.find('b:not(b b)')) == 1
    assert len(dom.find('b b b')) == 1999


def test_siblings_in_different_order():
    markup = ''.join(f'<b>{i}</b>-' for i in range(1, 4))
    dom = DOM(markup)
    assert [str(b.next()) for b in dom.find('b')] == ['<b>2</b>', '<b>3</b>', 'None']
    assert [str(b.previous()) for b in dom.find('b')] == ['None', '<b>1</b>', '<b>2</b>']
    assert [str(b.next_node()) for b in dom.find('b')] == ['-', '-', '-']
    assert [str(b.previous_node()) for b in dom.find('b')] == ['None', '-', '-']
    for element in dom.find('b'):
        element.strip()
    assert str(dom) == '1-2-3-'
