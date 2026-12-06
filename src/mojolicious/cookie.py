"""HTTP cookie parsing and generation."""

import re
from datetime import datetime
from email.utils import format_datetime
from typing import Literal
from urllib.parse import quote, unquote

type SameSite = Literal['lax', 'strict', 'none']

_COOKIE_RE = re.compile(r'([^=;,\s]+)\s*=\s*(?:"((?:\\.|[^"\\])*)"|([^;,\s]*))')


def parse_cookie(header: str) -> dict[str, str]:
    """Parse a `Cookie` header, the first value wins for duplicate names."""
    cookies: dict[str, str] = {}
    # Quoted values can contain separators, like in Perl's Mojo::Util::split_cookie_header
    for match in _COOKIE_RE.finditer(header):
        name, quoted, plain = match.groups()
        if name not in cookies:
            cookies[name] = unquote(re.sub(r'\\(.)', r'\1', quoted) if quoted is not None else plain)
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
    """Generate a `Set-Cookie` header value."""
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
