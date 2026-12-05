"""HTML/XML DOM parser and CSS selectors."""

import pytest
from markupsafe import Markup, escape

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
        assert str(dom.at('Bar')) == '<Bar baz="baz" />'
        assert DOM('<Foo />').at('foo') is not None

    def test_entities(self):
        dom = DOM('<p class="&lt;foo&gt;">&lt;bar&gt; &amp; &hearts; &#9829;</p>')
        assert dom.at('p').attr['class'] == '<foo>'
        assert dom.at('p').text() == '<bar> & ♥ ♥'
        assert str(dom) == '<p class="&lt;foo&gt;">&lt;bar&gt; &amp; ♥ ♥</p>'

    def test_attributes(self):
        dom = DOM('<div id=a data-foo="bar" class=\'x y\' disabled>Test</div>')
        assert dom.at('div').attr == {'id': 'a', 'data-foo': 'bar', 'class': 'x y', 'disabled': ''}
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

    def test_wonderful_screwups(self):
        dom = DOM("""
    <!DOCTYPE html>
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
    </html>""")
        assert dom.at('#screw-up > b').text() == '>la<>la<<>>la<'
        assert dom.at('#screw-up .ewww > a > img').attr['src'] == '/test.png'
        assert [img.attr['src'] for img in dom.find('#screw-up .ewww > img')] == ['/test2.png']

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


class TestParserSecurity:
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
        assert escape(dom.at('p')) == '<p>Text</p>'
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
