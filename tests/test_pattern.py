"""Route patterns."""

import re
from urllib.parse import quote, unquote

import pytest

from mojolicious.router import Pattern


def test_text_pattern():
    pattern = Pattern('/test/123')
    assert pattern.match('/test/123', is_endpoint=False) == {}
    assert pattern.match('/test', is_endpoint=False) is None


def test_placeholders_and_default_value():
    pattern = Pattern('/test/<controller>/:action', defaults={'action': 'index'})
    assert pattern.match('/test/foo/bar', is_endpoint=True) == {'controller': 'foo', 'action': 'bar'}
    assert pattern.match('/test/foo', is_endpoint=False) == {'controller': 'foo', 'action': 'index'}
    assert pattern.match('/test/foo/', is_endpoint=False) == {'controller': 'foo', 'action': 'index'}
    assert pattern.match('/test/', is_endpoint=False) is None
    assert pattern.render({'controller': 'foo'}, is_endpoint=False) == '/test/foo'

    pattern = Pattern().parse('/foo/:bar')
    pattern.defaults['bar'] = 'baz'
    assert pattern.match('/foo/bar', is_endpoint=False) == {'bar': 'bar'}
    assert pattern.match('/foo', is_endpoint=False) == {'bar': 'baz'}


def test_optional_placeholder_in_the_middle():
    pattern = Pattern('/test<name>123', defaults={'name': 'foo'})
    assert pattern.match('/test123', is_endpoint=True) == {'name': 'foo'}
    assert pattern.match('/testbar123', is_endpoint=True) == {'name': 'bar'}
    assert pattern.match('/test/123', is_endpoint=False) is None
    assert pattern.render({}, is_endpoint=False) == '/testfoo123'
    assert pattern.render({'name': 'bar'}, is_endpoint=False) == '/testbar123'

    pattern = Pattern('/test/:name/123', defaults={'name': 'foo'})
    assert pattern.match('/test/123', is_endpoint=True) == {'name': 'foo'}
    assert pattern.match('/test/bar/123', is_endpoint=True) == {'name': 'bar'}
    assert pattern.match('/test', is_endpoint=False) is None
    assert pattern.render({}, is_endpoint=False) == '/test/foo/123'
    assert pattern.render({'name': 'bar'}, is_endpoint=False) == '/test/bar/123'


def test_multiple_optional_placeholders_in_the_middle():
    pattern = Pattern('/test/:a/123/:b/456', defaults={'a': 'a', 'b': 'b'})
    assert pattern.match('/test/123/456', is_endpoint=True) == {'a': 'a', 'b': 'b'}
    assert pattern.match('/test/c/123/456', is_endpoint=True) == {'a': 'c', 'b': 'b'}
    assert pattern.match('/test/123/c/456', is_endpoint=True) == {'a': 'a', 'b': 'c'}
    assert pattern.match('/test/c/123/d/456', is_endpoint=True) == {'a': 'c', 'b': 'd'}
    assert pattern.render({}, is_endpoint=False) == '/test/a/123/b/456'
    assert pattern.render({'a': 'c', 'b': 'd'}, is_endpoint=False) == '/test/c/123/d/456'


def test_root():
    pattern = Pattern('/', defaults={'action': 'index'})
    assert pattern.unparsed == ''
    assert pattern.match('/test/foo/bar', is_endpoint=False) is None
    assert pattern.match('/', is_endpoint=False) == {'action': 'index'}
    assert pattern.render({}, is_endpoint=False) == ''
    assert pattern.render({'ext': 'txt'}, is_endpoint=True) == '.txt'


def test_constraints():
    pattern = Pattern(
        '/test/<controller>/:action/<id>', constraints={'id': r'\d+'}, defaults={'action': 'index', 'id': 1}
    )
    assert pattern.match('/test/foo/bar/203', is_endpoint=False) == {'controller': 'foo', 'action': 'bar', 'id': '203'}
    assert pattern.match('/test/foo/bar/baz', is_endpoint=False) is None
    assert pattern.render({'controller': 'zzz', 'action': 'index', 'id': 13}, is_endpoint=False) == '/test/zzz/index/13'
    assert pattern.render({'controller': 'zzz'}, is_endpoint=False) == '/test/zzz'


def test_quoted_placeholders():
    pattern = Pattern('/<:controller>test/<action>', defaults={'action': 'index'})
    assert pattern.match('/footest/bar', is_endpoint=False) == {'controller': 'foo', 'action': 'bar'}
    assert pattern.render({'controller': 'zzz', 'action': 'lala'}, is_endpoint=False) == '/zzztest/lala'
    assert pattern.match('/test/lala', is_endpoint=False) is None


def test_relaxed_and_wildcard():
    pattern = Pattern('/test/#controller/:action')
    assert pattern.match('/test/foo.bar/baz', is_endpoint=False) == {'controller': 'foo.bar', 'action': 'baz'}
    assert pattern.render({'controller': 'foo.bar', 'action': 'baz'}, is_endpoint=False) == '/test/foo.bar/baz'
    assert Pattern('/test/<#groovy>').match('/test/foo.bar', is_endpoint=False) == {'groovy': 'foo.bar'}

    pattern = Pattern('/test/<:controller>/<*action>')
    assert pattern.match('/test/foo/bar.baz/yada', is_endpoint=False) == {'controller': 'foo', 'action': 'bar.baz/yada'}
    pattern = Pattern('/tset/:controller/*action')
    assert pattern.match('/tset/foo/bar.baz/yada', is_endpoint=False) == {'controller': 'foo', 'action': 'bar.baz/yada'}
    assert (
        pattern.render({'controller': 'foo', 'action': 'bar.baz/yada'}, is_endpoint=False) == '/tset/foo/bar.baz/yada'
    )


def test_zero():
    pattern = Pattern('/:id')
    assert pattern.render({'id': 0}, is_endpoint=False) == '/0'
    pattern.defaults = {'id': 0}
    assert pattern.render({}, is_endpoint=False) == ''
    assert pattern.render({'id': 0}, is_endpoint=False) == ''
    assert pattern.render({'id': 1}, is_endpoint=False) == '/1'
    assert pattern.match('/0', is_endpoint=False) == {'id': '0'}


def test_regex_characters():
    pattern = Pattern('/:test')
    assert pattern.match('/test(test)(\\Qtest\\E)(', is_endpoint=False) == {'test': 'test(test)(\\Qtest\\E)('}
    pattern = Pattern('/.+<:test>')
    assert pattern.match('/.+test', is_endpoint=False) == {'test': 'test'}
    assert pattern.render({'test': '23'}, is_endpoint=False) == '/.+23'


def test_capture_groups():
    pattern = Pattern('/:a/:b', constraints={'a': r'(x|y)z'})
    assert pattern.match('/xz/foo', is_endpoint=True) == {'a': 'xz', 'b': 'foo'}
    pattern = Pattern('/<a:pair>/:b', types={'pair': re.compile(r'(\d)-(\d)')})
    assert pattern.match('/1-2/foo', is_endpoint=True) == {'a': '1-2', 'b': 'foo'}
    pattern = Pattern('/:a', constraints={'ext': r'(j)son'})
    assert pattern.match('/foo.json', is_endpoint=True) == {'a': 'foo', 'ext': 'json'}


@pytest.mark.parametrize('value', [unquote('abc%3Ccba'), unquote('abc%3Ecba'), unquote('abc%25cba'), 'abc%20cba'])
def test_unusual_values(value: str):
    pattern = Pattern('/:test')
    assert pattern.match(f'/{value}', is_endpoint=False) == {'test': value}
    assert pattern.render({'test': value}, is_endpoint=False) == '/' + quote(value)


def test_escaping():
    pattern = Pattern('/a b/<one>/<#two>/<*three>', constraints={'ext': r'.+'})
    values = {'one': '../admin', 'two': 'a/b', 'three': 'c/d?', 'ext': 'x/y'}
    assert pattern.render(values, is_endpoint=True) == '/a%20b/..%2Fadmin/a%2Fb/c/d%3F.x%2Fy'
    assert Pattern('/<one>', defaults={'one': 'a/b'}).render({'ext': 'txt'}, is_endpoint=True) == '/a%2Fb.txt'


def test_extension_detection():
    pattern = Pattern('/test', defaults={'action': 'index'}, constraints={'ext': ['xml', 'html']})
    assert pattern.match('/test.xml', is_endpoint=True) == {'action': 'index', 'ext': 'xml'}
    assert pattern.match('/test.html', is_endpoint=True) == {'action': 'index', 'ext': 'html'}
    assert pattern.match('/test.json', is_endpoint=False) is None

    pattern = Pattern('/test.json', defaults={'action': 'index'})
    assert pattern.match('/test.json', is_endpoint=True) == {'action': 'index'}
    assert pattern.match('/test', is_endpoint=False) is None

    pattern = Pattern('/test', defaults={'action': 'index'})
    assert pattern.match('/test.xml', is_endpoint=False) is None
    assert pattern.match('/test', is_endpoint=False) == {'action': 'index'}

    pattern = Pattern('/test', constraints={'ext': 'txt'}, defaults={'ext': None})
    assert pattern.match('/test.txt', is_endpoint=True) == {'ext': 'txt'}
    assert pattern.match('/test', is_endpoint=True) == {'ext': None}
    assert pattern.match('/test.xml', is_endpoint=False) is None


def test_versioned_pattern():
    pattern = Pattern('/:test/v1.0', defaults={'action': 'index', 'ext': 'html'})
    result = pattern.match('/foo/v1.0', is_endpoint=True)
    assert result is not None
    assert result == {'test': 'foo', 'action': 'index', 'ext': 'html'}
    assert pattern.render(result, is_endpoint=False) == '/foo/v1.0'
    assert pattern.render(result, is_endpoint=True) == '/foo/v1.0.html'
    assert pattern.render({**result, 'ext': None}, is_endpoint=True) == '/foo/v1.0'

    pattern = Pattern('/:test/v1.0', defaults={'a': 'b', 'ext': 'html'}, constraints={'ext': ['gz']})
    result = pattern.match('/foo/v1.0.gz', is_endpoint=True)
    assert result is not None
    assert result == {'test': 'foo', 'a': 'b', 'ext': 'gz'}
    assert pattern.render(result, is_endpoint=True) == '/foo/v1.0.gz'
    assert pattern.match('/foo/v2.0', is_endpoint=True) is None


def test_special_placeholder_names():
    pattern = Pattern('/:')
    assert pattern.match('/foo', is_endpoint=True) == {'': 'foo'}
    assert pattern.render({'': 'bar'}, is_endpoint=True) == '/bar'
    assert Pattern('/#').match('/foo.bar', is_endpoint=True) == {'': 'foo.bar'}
    assert Pattern('/*').match('/foo/bar', is_endpoint=True) == {'': 'foo/bar'}
    pattern = Pattern('/:/:0')
    assert pattern.match('/foo/bar', is_endpoint=True) == {'': 'foo', '0': 'bar'}
    assert pattern.render({'': 'bar', '0': 'baz'}, is_endpoint=True) == '/bar/baz'
    assert Pattern('/<:>test/<0>').match('/footest/bar', is_endpoint=True) == {'': 'foo', '0': 'bar'}
    assert Pattern('/<>test').match('/footest', is_endpoint=True) == {'': 'foo'}


def test_normalize_slashes():
    pattern = Pattern(':foo/')
    assert pattern.match('/bar', is_endpoint=True) == {'foo': 'bar'}
    assert pattern.render({'foo': 'bar'}, is_endpoint=True) == '/bar'
    pattern = Pattern('//:foo//bar/')
    assert pattern.match('/foo/bar', is_endpoint=True) == {'foo': 'foo'}
    assert pattern.render({'foo': 'foo'}, is_endpoint=True) == '/foo/bar'
    assert Pattern('//').match('/', is_endpoint=True) == {}
    assert Pattern('0').render({}, is_endpoint=True) == '/0'


def test_optional_extension_with_constraint():
    pattern = Pattern('/', defaults={'ext': 'txt'}, constraints={'ext': ['txt']})
    assert pattern.match('/', is_endpoint=True) == {'ext': 'txt'}
    assert pattern.match('/.txt', is_endpoint=True) == {'ext': 'txt'}
    assert pattern.match('/.json', is_endpoint=True) is None

    pattern = Pattern('/test', constraints={'ext': ['txt']})
    assert pattern.match('/test.txt', is_endpoint=True) == {'ext': 'txt'}
    assert pattern.match('/test/.txt', is_endpoint=True) == {'ext': 'txt'}
    assert pattern.match('/test', is_endpoint=True) is None

    pattern = Pattern('/test', defaults={'ext': 'txt'}, constraints={'ext': ['txt']})
    assert pattern.match('/test', is_endpoint=True) == {'ext': 'txt'}
    assert pattern.match('/test/', is_endpoint=True) == {'ext': 'txt'}
    assert pattern.match('/test.json', is_endpoint=True) is None


def test_successive_placeholders():
    pattern = Pattern('/<a>-<b>-<c>', constraints={'ext': ['html']})
    assert pattern.match('/1-2-3-4.html', is_endpoint=True) == {'a': '1-2', 'b': '3', 'c': '4', 'ext': 'html'}
    assert pattern.match('/-----.html', is_endpoint=True) == {'a': '-', 'b': '-', 'c': '-', 'ext': 'html'}
    assert pattern.match('/1-2.html', is_endpoint=True) is None
    assert pattern.match('/1-2-3/4.html', is_endpoint=True) is None
    assert pattern.describe(is_endpoint=True) == r'/([^/.]+)\-([^/.]+)\-([^/.]+)/?\.(html)$'

    pattern = Pattern('/foo-<a>-<b>-bar/<c><d>.baz')
    result = {'a': '1-bar', 'b': '2', 'c': '34', 'd': '5'}
    assert pattern.match('/foo-1-bar-2-bar/345.baz', is_endpoint=False) == result
    assert pattern.match('/foo-1-2/34.baz', is_endpoint=False) is None

    pattern = Pattern('/<a>-<b>-<c>-edit')
    assert pattern.match('/1-2-3-4-edit', is_endpoint=False) == {'a': '1-2', 'b': '3', 'c': '4'}
    assert pattern.match('/1-edit-2-3-edit', is_endpoint=False) == {'a': '1-edit', 'b': '2', 'c': '3'}
    assert pattern.match('/-------edit', is_endpoint=False) == {'a': '--', 'b': '-', 'c': '-'}
    assert pattern.match('/1-2-edit', is_endpoint=False) is None
    assert pattern.match('/1-edit-2-3', is_endpoint=False) is None
    # Used to take several seconds
    assert pattern.match('/1-edit' + '-' * 2000, is_endpoint=False) is None

    # Other placeholder types
    result = {'a': '1-2', 'b': '3', 'c': '4'}
    assert Pattern('/<a>-<b><#c>').match('/1-2-34', is_endpoint=False) == result
    assert Pattern('/<a>-<b><c>', constraints={'c': r'\d+'}).match('/1-2-34', is_endpoint=False) == result

    # Successive placeholders followed by another kind
    pattern = Pattern('/<a>-<b>-<c:num>', types={'num': r'[0-9]+'})
    assert pattern.match('/1-2-3-4', is_endpoint=True) == {'a': '1-2', 'b': '3', 'c': '4'}
    assert pattern.match('/1-2-3-x', is_endpoint=True) is None
    pattern = Pattern('/<a>-<b><#c>x/<d>')
    assert pattern.match('/1-2.3x/4', is_endpoint=True) == {'a': '1', 'b': '2', 'c': '.3', 'd': '4'}
    pattern = Pattern('/<a>-<b>-<*c>/end')
    assert pattern.match('/1-2-3/4-5/end', is_endpoint=True) == {'a': '1', 'b': '2', 'c': '3/4-5'}
    pattern = Pattern('/<a>-<b><#c>', constraints={'ext': ['html']})
    assert pattern.match('/1-23.html', is_endpoint=True) == {'a': '1', 'b': '2', 'c': '3', 'ext': 'html'}
    pattern = Pattern('/<a>-<b><#c>.<d>', constraints={'ext': ['html']})
    result = {'a': '1', 'b': '2', 'c': '3', 'd': '4', 'ext': 'html'}
    assert pattern.match('/1-23.4.html', is_endpoint=True) == result
    # Used to take several minutes
    pattern = Pattern('/<a>-<b>-<c>-<#d>x')
    assert pattern.match('/' + '-' * 1000 + '/x', is_endpoint=True) is None
    pattern = Pattern('/<a>-<b>-<c>-<d:num>', types={'num': r'[0-9]+'})
    assert pattern.match('/' + 'a-' * 1000 + '!', is_endpoint=True) is None

    # Optional placeholder
    pattern = Pattern('/<a>-<b>-edit', defaults={'b': 'test'})
    assert pattern.match('/1-2-edit', is_endpoint=False) == {'a': '1', 'b': '2'}
    assert pattern.match('/1--edit', is_endpoint=False) == {'a': '1', 'b': 'test'}
    assert pattern.match('/1-edit', is_endpoint=False) is None


def test_unicode():
    pattern = Pattern('/<one>♥<two>')
    result = pattern.match('/i♥mojolicious', is_endpoint=False)
    assert result is not None
    assert result == {'one': 'i', 'two': 'mojolicious'}
    assert pattern.render(result, is_endpoint=True) == '/i%E2%99%A5mojolicious'


def test_placeholder_types():
    pattern = Pattern('/foo/<bar:num>/baz', types={'num': r'\d+'})
    assert pattern.match('/foo/23/baz', is_endpoint=True) == {'bar': '23'}
    assert pattern.render({'bar': 23}, is_endpoint=True) == '/foo/23/baz'
    assert pattern.match('/foo/bar/baz', is_endpoint=True) is None

    pattern = Pattern('/foo/<bar:color>/baz', types={'color': ['blue', 'red']})
    assert pattern.match('/foo/blue/baz', is_endpoint=False) == {'bar': 'blue'}
    assert pattern.match('/foo/green/baz', is_endpoint=False) is None

    pattern = Pattern('/foo/<bar:unknown>')
    assert pattern.match('/foo/23', is_endpoint=True) is None
    assert pattern.match('/foo', is_endpoint=True) is None
