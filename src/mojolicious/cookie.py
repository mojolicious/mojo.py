"""HTTP cookie parsing and generation."""

import re
from datetime import datetime
from email.utils import format_datetime
from typing import Literal
from urllib.parse import quote, unquote

type SameSite = Literal['lax', 'strict', 'none']


def parse_cookie(header: str) -> dict[str, str]:
    """Parse a `Cookie` header, the first value wins for duplicate names."""
    cookies: dict[str, str] = {}
    # Quotes do not protect semicolons (RFC 6265)
    for pair in header.split(';'):
        name, separator, value = pair.partition('=')
        name, value = name.strip(), value.strip()
        if not separator or not name or name in cookies:
            continue
        if len(value) > 1 and value[0] == value[-1] == '"':
            value = re.sub(r'\\(.)', r'\1', value[1:-1])
        cookies[name] = unquote(value)
    return cookies


def stringify_cookie(
    name: str,
    value: str,
    *,
    domain: str | None = None,
    expires: datetime | None = None,
    http_only: bool = False,
    max_age: int | None = None,
    path: str | None = None,
    partitioned: bool = False,
    same_site: SameSite | None = None,
    secure: bool = False,
) -> str:
    """Generate a `Set-Cookie` header value, semicolons in the name, domain or path raise `ValueError`."""
    # Browsers would treat everything after a semicolon as attributes
    if any(';' in part for part in (name, domain, path) if part is not None):
        raise ValueError(f'Invalid characters in cookie "{name}"')
    parts = [f'{name}={quote(value, safe="")}']
    if domain is not None:
        parts.append(f'Domain={domain}')
    if expires is not None:
        parts.append(f'Expires={format_datetime(expires, usegmt=True)}')
    if http_only:
        parts.append('HttpOnly')
    if max_age is not None:
        parts.append(f'Max-Age={max_age}')
    if path is not None:
        parts.append(f'Path={path}')
    if partitioned:
        parts.append('Partitioned')
    if same_site is not None:
        parts.append(f'SameSite={same_site.capitalize()}')
    if secure:
        parts.append('Secure')
    return '; '.join(parts)
