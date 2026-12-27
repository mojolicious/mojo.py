"""Cookie based sessions."""

import base64
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from typing import TYPE_CHECKING, Any, cast

from mojolicious.cookie import SameSite

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context


@dataclass
class Session:
    """Session manager storing session data in signed (or optionally encrypted) cookies.

    The special keys `expiration` (lifetime in seconds) and `expires` (absolute epoch time, `1` deletes the session)
    can be used to control the session lifetime. An expiration of `0` lets the session last until the browser is
    closed.

    >>> app.session.cookie_name = 'myapp'
    >>> app.session.encrypted = True  # requires the "cryptography" package
    """

    app: 'App'
    """Application this session manager belongs to."""

    cookie_name: str = 'mojolicious'
    """Name of the session cookie.

    >>> app.session.cookie_name = 'myapp'
    """

    cookie_domain: str | None = None
    """Domain of the session cookie, limited to the current host by default.

    >>> app.session.cookie_domain = '.example.com'
    """

    cookie_path: str = '/'
    """Path of the session cookie.

    >>> app.session.cookie_path = '/app'
    """

    encrypted: bool = False
    """Encrypt session cookies instead of just signing them, requires the `cryptography` package.

    >>> app.session.encrypted = True
    """

    expiration: int = 3600
    """Default lifetime of sessions in seconds, renewed with every response that stores the session.

    >>> app.session.expiration = 604800
    """

    http_only: bool = True
    """Do not let JavaScript access the session cookie.

    >>> app.session.http_only = False
    """

    partitioned: bool = False
    """Use partitioned storage for the session cookie, for applications embedded into other sites.

    >>> app.session.partitioned = True
    >>> app.session.secure = True
    """

    same_site: SameSite = 'lax'
    """Limit the session cookie to requests from the same site (`strict`, `lax`, or `none`).

    >>> app.session.same_site = 'strict'
    """

    secure: bool = False
    """Only send the session cookie with HTTPS requests.

    >>> app.session.secure = True
    """

    def load(self, ctx: 'Context') -> dict[str, Any] | None:
        """Load session data from the request cookie, returns `None` if there is no valid session.

        >>> data = app.session.load(ctx)
        """
        if (cookie := ctx.req.cookies.get(self.cookie_name)) is None:
            return None
        secrets = self.app.secrets
        value = (
            _decrypt(secrets, self.cookie_name, cookie) if self.encrypted else verify(secrets, self.cookie_name, cookie)
        )
        if value is None:
            ctx.log.trace('Session cookie could not be verified')
            return None

        try:
            data = json.loads(value)
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        session = cast(dict[str, Any], data)
        expiration = session.get('expiration', self.expiration)
        expires = session.pop('expires', None)
        if expires is None and expiration:
            return None
        if expires is not None and expires <= time.time():
            return None
        if 'next_flash' in session:
            session['flash'] = session.pop('next_flash')
        return session

    def store(self, ctx: 'Context', data: dict[str, Any]) -> None:
        """Store session data in a response cookie.

        >>> app.session.store(ctx, {'user': 'sri'})
        """
        data.pop('flash', None)
        if not data and self.cookie_name not in ctx.req.cookies:
            return
        # Without expiration the cookie lasts until the browser is closed
        expiration = data.get('expiration', self.expiration)
        if (expires := data.pop('expires', None)) or expiration:
            data['expires'] = expires or int(time.time()) + int(expiration)

        value = json.dumps(data, separators=(',', ':'))
        secret = self.app.secrets[0]
        cookie = _encrypt(secret, self.cookie_name, value) if self.encrypted else sign(secret, self.cookie_name, value)
        ctx.res.set_cookie(
            self.cookie_name,
            cookie,
            expires=datetime.fromtimestamp(data['expires'], UTC) if 'expires' in data else None,
            http_only=self.http_only,
            partitioned=self.partitioned,
            domain=self.cookie_domain,
            path=self.cookie_path,
            same_site=self.same_site,
            secure=self.secure,
        )


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def _b64decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + '=' * (-len(data) % 4))


def _hmac(secret: str, value: str) -> str:
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def sign(secret: str, name: str, value: str) -> str:
    """Sign a cookie value with HMAC-SHA256, the result is safe to use in cookies."""
    encoded = _b64encode(value.encode())
    # The name is signed too, so values signed for one cookie cannot be used for another (like the session)
    return f'{encoded}--{_hmac(secret, f"{name}={encoded}")}'


def verify(secrets: list[str], name: str, cookie: str) -> str | None:
    """Verify a signed cookie value with all secrets and return the original value."""
    encoded, sep, signature = cookie.rpartition('--')
    if not sep:
        return None
    for secret in secrets:
        # Bytes, because comparing strings with non-ASCII characters raises an exception
        if hmac.compare_digest(_hmac(secret, f'{name}={encoded}').encode(), signature.encode()):
            try:
                return _b64decode(encoded).decode()
            except ValueError:
                return None
    return None


@cache
def _key(secret: str) -> bytes:
    return hashlib.scrypt(secret.encode(), salt=b'mojolicious.session', n=2**14, r=8, p=1, dklen=32)


# Standard base64 has no "-", so the "--" separator is unambiguous (same format as mojo.js)
def _std_b64encode(data: bytes) -> str:
    return base64.b64encode(data).decode().rstrip('=')


def _std_b64decode(data: str) -> bytes:
    return base64.b64decode(data + '=' * (-len(data) % 4), validate=True)


def _encrypt(secret: str, name: str, value: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    # The name is authenticated too, like for signed cookies
    encrypted = AESGCM(_key(secret)).encrypt(nonce, value.encode(), name.encode())
    return f'{_std_b64encode(encrypted)}--{_std_b64encode(nonce)}'


def _decrypt(secrets: list[str], name: str, cookie: str) -> str | None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if (match := re.fullmatch(r'([^-]+)--([^-]+)', cookie)) is None:
        return None
    encrypted, nonce = match.groups()
    for secret in secrets:
        try:
            value = AESGCM(_key(secret)).decrypt(_std_b64decode(nonce), _std_b64decode(encrypted), name.encode())
            return value.decode()
        except (InvalidTag, ValueError):
            continue
    return None
