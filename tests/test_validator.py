"""Form and JSON schema validation."""

from pathlib import Path

import pytest

from mojolicious.body import Upload
from mojolicious.validator import Validator, mask_csrf_token, unmask_csrf_token

HOME = Path(__file__).parent / 'support' / 'full_app'


class TestValidator:
    def test_form_validation(self):
        validator = Validator()
        validator.add_check('even', lambda v, name, value: int(value) % 2 == 0)
        data = {'name': [' sri '], 'age': ['42'], 'tags': ['a, b,,c'], 'empty': [''], 'odd': ['3'], 'pw': ['x']}
        v = validator.validation({**data, 'pw2': ['x']})
        assert v.required('name', 'trim').size(1, 5).like(r'^[a-z]+$').is_valid()
        assert v.required('age').num(0, 150).check('even').is_valid()
        assert v.optional('tags', 'comma_separated').in_('a', 'b', 'c').get_all() == ['a', 'b', 'c']
        assert not v.optional('empty').is_valid()
        v.required('odd').check('even')
        v.required('missing')
        v.required('pw').equal_to('pw2')
        assert v.has_error()
        assert v.failed == ['missing', 'odd']
        assert v.error('odd') == ['even']
        assert v.error('missing') == ['required']
        assert v.passed == ['age', 'name', 'pw', 'tags']
        assert v.output == {'name': 'sri', 'age': '42', 'tags': ['a', 'b', 'c'], 'pw': 'x'}

    def test_csrf(self):
        validator = Validator()
        token = 'a1b2c3d4' * 5
        masked = mask_csrf_token(token)
        assert not validator.validation({'csrf_token': [masked]}, token).csrf_protect().has_error()
        assert validator.validation({'csrf_token': [masked]}, 'ff' * 20).csrf_protect().error('csrf_token') == [
            'csrf_protect'
        ]
        assert validator.validation({'csrf_token': [token]}, token).csrf_protect().has_error('csrf_token')
        assert validator.validation({}, token).csrf_protect().has_error('csrf_token')
        assert validator.validation({'csrf_token': [masked]}, None).csrf_protect().has_error('csrf_token')

    def test_csrf_masking(self):
        token = 'a1b2c3d4' * 5
        first, second = mask_csrf_token(token), mask_csrf_token(token)
        assert first != second
        assert len(first) == 80
        assert unmask_csrf_token(first) == unmask_csrf_token(second) == token
        for invalid in ('', 'abc', 'xyz' * 20, 'A1' * 40, 'a1' * 41):
            assert unmask_csrf_token(invalid) is None

    def test_json_schema(self):
        validator = Validator()
        validator.add_schema({'type': 'object', 'properties': {'a': {'type': 'integer'}}}, 'test')
        result = validator.schema('test')({'a': 'x'})
        assert not result.is_valid
        assert result.errors[0].instance_path == '/a'
        assert result.errors[0].schema_path == '/properties/a/type'
        assert validator.schema({'$id': 'other', 'type': 'string'})('x').is_valid
        assert validator.schema('other')('x').is_valid
        with pytest.raises(LookupError):
            validator.schema('missing')

    def test_inline_schema_cache(self, monkeypatch):
        compiled: list[object] = []
        compile_schema = Validator._compile
        monkeypatch.setattr(
            Validator, '_compile', staticmethod(lambda schema: compiled.append(schema) or compile_schema(schema))
        )
        validator = Validator()
        assert validator.schema({'type': 'integer', 'minimum': 1})(2).is_valid
        assert not validator.schema({'minimum': 1, 'type': 'integer'})(0).is_valid
        assert len(compiled) == 1
        assert validator.schema({'type': 'string'})('x').is_valid
        assert len(compiled) == 2

    def test_filters_and_uploads(self):
        validator = Validator()
        validator.add_filter('upper', lambda value: value.upper() if isinstance(value, str) else value)
        upload = Upload('file', 'a.txt', 'text/plain')
        v = validator.validation({'name': ['sri'], 'file': [upload], 'num': ['abc']})
        assert v.has_data
        assert v.required('name', 'upper').get() == 'SRI'
        assert v.required('file').upload().size(0, 10).is_valid()
        assert not v.required('num').num().is_valid()
        # Too many digits for an integer
        assert not validator.validation({'num': ['1' * 5000]}).required('num').num().is_valid()
        assert v.get_all('missing') == []
        assert not validator.validation({}).has_data
        upload.close()
        with pytest.raises(ValueError, match='Schema needs a name'):
            validator.add_schema({'type': 'object'})
        # Invalid schemas raise builtin exceptions, not ones from the JSON schema implementation
        with pytest.raises(ValueError, match='Invalid JSON schema'):
            validator.add_schema({'type': 'nope'}, 'broken')
        with pytest.raises(ValueError, match='Invalid JSON schema'):
            validator.schema({'type': 'nope'})
        with pytest.raises(ValueError, match='Invalid JSON schema'):
            validator.schema({'$ref': '#/nope'})({})
