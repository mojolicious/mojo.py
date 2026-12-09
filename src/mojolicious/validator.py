"""JSON schema and form validation."""

import hmac
import json
import re
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from jsonschema.exceptions import SchemaError
from jsonschema.protocols import Validator as SchemaValidator
from jsonschema.validators import validator_for
from referencing.exceptions import Unresolvable

from mojolicious.body import Upload
from mojolicious.cache import Cache

type Value = str | Upload
type Check = Callable[..., bool]
type Filter = Callable[[Value], Value | list[Value] | None]
# Built-in names are listed for completion, custom ones can be added to the validator
type CheckName = Literal['equal_to', 'in', 'like', 'num', 'size', 'upload'] | str
type FilterName = Literal['comma_separated', 'not_empty', 'trim'] | str


@dataclass(slots=True, frozen=True)
class ValidatorError:
    """JSON schema validation error, the wording of `message` is not part of the stable API."""

    instance_path: str
    schema_path: str
    message: str


@dataclass(slots=True, frozen=True)
class ValidatorResult:
    """Result of a JSON schema validation."""

    errors: list[ValidatorError]

    @property
    def is_valid(self) -> bool:
        """Check if the data was valid."""
        return not self.errors


def _equal_to(v: 'Validation', name: str, value: Value, other: str) -> bool:
    others = v.input.get(other, [])
    return bool(others) and others[-1] == value


def _in(v: 'Validation', name: str, value: Value, *choices: str) -> bool:
    return value in choices


def _like(v: 'Validation', name: str, value: Value, regex: str | re.Pattern[str]) -> bool:
    return isinstance(value, str) and re.search(regex, value) is not None


def _num(v: 'Validation', name: str, value: Value, minimum: float | None = None, maximum: float | None = None) -> bool:
    if isinstance(value, Upload) or re.fullmatch(r'-?[0-9]+', value) is None:
        return False
    try:
        number = int(value)
    except ValueError:
        # Too many digits
        return False
    return (minimum is None or number >= minimum) and (maximum is None or number <= maximum)


def _size(v: 'Validation', name: str, value: Value, minimum: int, maximum: int) -> bool:
    return minimum <= (value.size if isinstance(value, Upload) else len(value)) <= maximum


def _upload(v: 'Validation', name: str, value: Value) -> bool:
    return isinstance(value, Upload)


def _comma_separated(value: Value) -> Value | list[Value]:
    if isinstance(value, Upload):
        return value
    return [part.strip() for part in value.split(',') if part.strip()]


def _not_empty(value: Value) -> Value | None:
    return None if value == '' else value


def _trim(value: Value) -> Value:
    return value if isinstance(value, Upload) else value.strip()


@dataclass
class Validator:
    """Validate data with JSON schemas, and form parameters with checks and filters.

    >>> app.validator.add_schema({'type': 'object', 'properties': {'test': {'type': 'number'}}}, 'test_form')
    >>> app.validator.add_check('even', lambda v, name, value: int(value) % 2 == 0)
    """

    checks: dict[str, Check] = field(
        default_factory=lambda: {
            'equal_to': _equal_to,
            'in': _in,
            'like': _like,
            'num': _num,
            'size': _size,
            'upload': _upload,
        }
    )
    filters: dict[str, Filter] = field(
        default_factory=lambda: {
            'comma_separated': _comma_separated,
            'not_empty': _not_empty,
            'trim': _trim,
        }
    )
    _schemas: dict[str, SchemaValidator] = field(default_factory=dict[str, SchemaValidator], init=False, repr=False)
    # Inline schemas are usually created in actions, so they would otherwise be compiled for every request (like Ajv)
    _inline: Cache[SchemaValidator] = field(default_factory=Cache[SchemaValidator], init=False, repr=False)

    def add_check(self, name: str, check: Check) -> 'Validator':
        """Register a check, it gets the validation, the field name, the value, and arguments, and returns `True` if
        the value is valid."""
        self.checks[name] = check
        return self

    def add_filter(self, name: str, filter_: Filter) -> 'Validator':
        """Register a filter, it gets the value and returns a new value, a list of values, or `None` to remove it."""
        self.filters[name] = filter_
        return self

    def add_schema(self, schema: Mapping[str, Any], name: str | None = None) -> 'Validator':
        """Register a JSON schema by name or `$id`."""
        key = name if name is not None else schema.get('$id')
        if key is None:
            raise ValueError('Schema needs a name or an "$id"')
        self._schemas[key] = self._compile(schema)
        return self

    def schema(self, schema: Mapping[str, Any] | str) -> Callable[[Any], ValidatorResult]:
        """Get a validation function for a named or inline JSON schema."""
        if isinstance(schema, str):
            if (compiled := self._schemas.get(schema)) is None:
                raise LookupError(f'Invalid schema "{schema}"')
        elif (schema_id := schema.get('$id')) is not None:
            if (compiled := self._schemas.get(schema_id)) is None:
                compiled = self._schemas[schema_id] = self._compile(schema)
        else:
            compiled = self._compile_inline(schema)

        def validate(data: Any) -> ValidatorResult:
            try:
                errors = [
                    ValidatorError(
                        instance_path=_pointer(error.absolute_path),
                        schema_path=_pointer(error.absolute_schema_path),
                        message=error.message,
                    )
                    for error in compiled.iter_errors(data)
                ]
            except Unresolvable as error:
                # References are only resolved during validation
                raise ValueError(f'Invalid JSON schema: {error}') from error
            return ValidatorResult(errors)

        return validate

    def validation(self, data: Mapping[str, Sequence[Value]], csrf_token: str | None = None) -> 'Validation':
        """Create a new form validation."""
        return Validation(self, data, csrf_token)

    def _compile_inline(self, schema: Mapping[str, Any]) -> SchemaValidator:
        try:
            key = json.dumps(schema, sort_keys=True)
        # Values that are not JSON cannot be used as cache key
        except TypeError:
            return self._compile(schema)
        if (compiled := self._inline.get(key)) is None:
            compiled = self._compile(schema)
            self._inline.set(key, compiled)
        return compiled

    @staticmethod
    def _compile(schema: Mapping[str, Any]) -> SchemaValidator:
        schema = dict(schema)
        cls = validator_for(schema)
        try:
            cls.check_schema(schema)
        except SchemaError as error:
            raise ValueError(f'Invalid JSON schema: {error.message}') from error
        return cls(schema)


class Validation:
    """Form validation, checks are applied to the current field, which is selected with `required` or `optional`.

    >>> v = await ctx.validation()
    >>> v.required('name', 'trim').size(1, 20).like(r'^[a-z]+$')
    >>> v.optional('age').num(0, 150)
    >>> if v.has_error(): ...
    """

    def __init__(
        self, validator: Validator, data: Mapping[str, Sequence[Value]], csrf_token: str | None = None
    ) -> None:
        self.csrf_token = csrf_token
        self.input = data
        self.output: dict[str, Value | list[Value]] = {}
        self.topic: str | None = None
        self.validator = validator
        self._errors: dict[str, list[Any]] = {}

    def check(self, check: CheckName, *args: Any) -> 'Validation':
        """Apply a check to the current field."""
        name = self.topic
        if name is None or name in self._errors or name not in self.output:
            return self
        fn = self.validator.checks[check]
        for value in self.get_all(name):
            if not fn(self, name, value, *args):
                del self.output[name]
                self._errors[name] = [check, *args]
                break
        return self

    def csrf_protect(self) -> 'Validation':
        """Check the masked token in the `csrf_token` field against the token stored in the session."""
        token = self.input.get('csrf_token', [None])[-1]
        unmasked = unmask_csrf_token(token) if isinstance(token, str) else None
        if self.csrf_token is None or unmasked is None or not hmac.compare_digest(unmasked, self.csrf_token):
            self._errors['csrf_token'] = ['csrf_protect']
        return self

    def equal_to(self, other: str) -> 'Validation':
        """Value needs to be equal to the value of another field."""
        return self.check('equal_to', other)

    def error(self, name: str) -> list[Any] | None:
        """Get the failed check and its arguments for a field."""
        return self._errors.get(name)

    def get_all(self, name: str | None = None) -> list[Value]:
        """Get all validated values of a field, or of the current field."""
        name = name or self.topic
        if name is None or (value := self.output.get(name)) is None:
            return []
        return value if isinstance(value, list) else [value]

    @property
    def failed(self) -> list[str]:
        """Names of all fields that failed validation."""
        return sorted(self._errors)

    @property
    def has_data(self) -> bool:
        """Check if there is any input data."""
        return bool(self.input)

    def has_error(self, name: str | None = None) -> bool:
        """Check if validation failed for a field, or for any field."""
        return bool(self._errors) if name is None else name in self._errors

    def in_(self, *choices: str) -> 'Validation':
        """Value needs to be one of the choices."""
        return self.check('in', *choices)

    def is_valid(self, name: str | None = None) -> bool:
        """Check if validation passed for a field, or the current field."""
        name = name or self.topic
        return name is not None and name in self.output and name not in self._errors

    def like(self, regex: str | re.Pattern[str]) -> 'Validation':
        """Value needs to match the regular expression."""
        return self.check('like', regex)

    def num(self, minimum: float | None = None, maximum: float | None = None) -> 'Validation':
        """Value needs to be an integer, optionally within a range."""
        return self.check('num', minimum, maximum)

    def optional(self, name: str, *filters: FilterName) -> 'Validation':
        """Select an optional field for validation, filters are applied to the values first."""
        self.topic = name
        values = list(self.input.get(name, []))
        for filter_ in filters:
            fn = self.validator.filters[filter_]
            filtered: list[Value] = []
            for value in values:
                if isinstance(result := fn(value), list):
                    filtered.extend(result)
                elif result is not None:
                    filtered.append(result)
            values = filtered
        if values and not all(value == '' for value in values):
            self.output[name] = values[0] if len(values) == 1 else values
        return self

    def get(self, name: str | None = None) -> Value | None:
        """Get the last validated value of a field, or of the current field."""
        values = self.get_all(name)
        return values[-1] if values else None

    @property
    def passed(self) -> list[str]:
        """Names of all fields that passed validation."""
        return sorted(name for name in self.output if name not in self._errors)

    def required(self, name: str, *filters: FilterName) -> 'Validation':
        """Select a required field for validation, filters are applied to the values first."""
        self.optional(name, *filters)
        if name not in self.output:
            self._errors[name] = ['required']
        return self

    def size(self, minimum: int, maximum: int) -> 'Validation':
        """Value length, or upload size, needs to be within the range."""
        return self.check('size', minimum, maximum)

    def upload(self) -> 'Validation':
        """Value needs to be a file upload."""
        return self.check('upload')


def _pointer(path: Any) -> str:
    return ''.join(f'/{str(part).replace("~", "~0").replace("/", "~1")}' for part in path)


def mask_csrf_token(token: str) -> str:
    """Mask a hex encoded CSRF token with a fresh random value, so it changes with every response, to protect against
    BREACH attacks on compressed responses."""
    raw = bytes.fromhex(token)
    mask = secrets.token_bytes(len(raw))
    return mask.hex() + bytes(a ^ b for a, b in zip(mask, raw, strict=True)).hex()


def unmask_csrf_token(masked: str) -> str | None:
    """Unmask a CSRF token masked with `mask_csrf_token`, returns `None` for invalid tokens."""
    if re.fullmatch(r'(?:[0-9a-f]{2})+', masked) is None or len(masked) % 4:
        return None
    raw = bytes.fromhex(masked)
    half = len(raw) // 2
    return bytes(a ^ b for a, b in zip(raw[:half], raw[half:], strict=True)).hex()
