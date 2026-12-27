"""Small utilities shared across Mojolicious."""

import inspect
import re
from collections.abc import Awaitable
from http import HTTPStatus
from typing import Any, cast
from urllib.parse import quote

import yaml
from markupsafe import Markup as Markup  # Single import point for every module, so markupsafe could be replaced


class HTTPError(Exception):
    """Exception that results in a specific HTTP status code.

    The message defaults to the standard reason phrase, and is only shown to clients in development mode.

    >>> raise HTTPError(400, 'Invalid input')
    """

    def __init__(self, status: int, message: str | None = None) -> None:
        super().__init__(message if message is not None else status_message(status))
        self.status = status
        """HTTP status code.

        >>> HTTPError(404).status
        404
        """


def status_message(status: int) -> str:
    """Get the standard reason phrase for an HTTP status code."""
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return 'Unknown'


async def maybe_await[T](value: T | Awaitable[T]) -> T:
    """Await the value if it is awaitable, so sync and async callbacks can be mixed."""
    if inspect.isawaitable(value):
        return await cast(Awaitable[T], value)
    return cast(T, value)


_HEADER_PARAM_RE = re.compile(r'^[\s;,]*([^=;, ]+)\s*(?:=\s*(?:"((?:\\.|[^"\\])*)"|([^;, ]*)))?')


def content_disposition(filename: str) -> str:
    """Generate a `Content-Disposition` header value for a download, with an ASCII fallback for older clients."""
    fallback = ''.join(char if 32 <= ord(char) < 127 and char not in '"\\' else '_' for char in filename)
    value = f'attachment; filename="{fallback}"'
    if fallback != filename:
        value += f"; filename*=UTF-8''{quote(filename, safe='')}"
    return value


def escape_path(value: str, *, slash: bool = False) -> str:
    """Escape text for use in a URL path.

    Characters like "?", "#" or "%" cannot change the meaning of the URL. Slashes are only preserved with `slash`.
    """
    # These are also allowed in path segments (RFC 3986, section 3.3)
    return quote(value, safe="!$&'()*+,;=:@" + ('/' if slash else ''))


def header_params(value: str) -> tuple[dict[str, str], str]:
    """Parse `key=value` parameters from the start of a header value, returns the parameters and the remainder."""
    params: dict[str, str] = {}
    while (match := _HEADER_PARAM_RE.match(value)) is not None:
        name = match.group(1).lower()
        if name in params:
            break
        quoted, plain = match.group(2), match.group(3)
        params[name] = re.sub(r'\\(.)', r'\1', quoted) if quoted is not None else (plain or '')
        value = value[match.end() :]
        if value.lstrip().startswith(','):
            break
    return params, value


def json_pointer(data: Any, pointer: str) -> tuple[bool, Any]:
    """Resolve a JSON Pointer (RFC 6901), returns a tuple of whether the value exists and the value itself."""
    if pointer == '':
        return True, data
    if not pointer.startswith('/'):
        return False, None
    for part in pointer[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        if isinstance(data, dict) and key in data:
            data = cast(dict[str, Any], data)[key]
        elif isinstance(data, list) and key.isdigit() and int(key) < len(cast(list[Any], data)):
            data = cast(list[Any], data)[int(key)]
        else:
            return False, None
    return True, data


def yaml_dump(data: Any) -> str:
    """Serialize data as YAML, keeping key order and Unicode characters."""
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def yaml_load(content: str | bytes) -> Any:
    """Parse YAML, syntax errors raise `ValueError` (like `json.loads()`)."""
    try:
        return yaml.safe_load(content)
    except yaml.YAMLError as error:
        raise ValueError(str(error)) from error
