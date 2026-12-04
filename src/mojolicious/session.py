"""Cookie based sessions."""

import base64
import hashlib
import hmac
import json
import os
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
    can be used to control the session lifetime.

    >>> app.session.cookie_name = 'myapp'
    >>> app.session.encrypted = True  # requires the "cryptography" package
    """

    app: 'App'
    cookie_name: str = 'mojolicious'
    cookie_domain: str | None = None
    cookie_path: str = '/'
    encrypted: bool = False
    expiration: int = 3600
    http_only: bool = True
    partitioned: bool = False
    same_site: SameSite = 'lax'
    secure: bool = False

    def load(self, ctx: 'Context') -> dict[str, Any] | None:
        """Load session data from the request cookie."""
        if (cookie := ctx.req.cookies.get(self.cookie_name)) is None:
            return None
        secrets = self.app.secrets
        value = _decrypt(secrets, cookie) if self.encrypted else verify(secrets, cookie)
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
        if session.get('expires', 0) <= time.time():
            return None
        if 'next_flash' in session:
            session['flash'] = session.pop('next_flash')
        return session

    def store(self, ctx: 'Context', data: dict[str, Any]) -> None:
        """Store session data in a response cookie."""
        data.pop('flash', None)
        if not data and self.cookie_name not in ctx.req.cookies:
            return
        if data.get('expires') != 1:
            data['expires'] = int(time.time()) + int(data.get('expiration', self.expiration))

        value = json.dumps(data, separators=(',', ':'))
        secret = self.app.secrets[0]
        cookie = _encrypt(secret, value) if self.encrypted else sign(secret, value)
        ctx.res.set_cookie(
            self.cookie_name,
            cookie,
            expires=datetime.fromtimestamp(data['expires'], UTC),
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


def sign(secret: str, value: str) -> str:
    """Sign a value with HMAC-SHA256, the result is safe to use in cookies."""
    encoded = _b64encode(value.encode())
    return f'{encoded}--{_hmac(secret, encoded)}'


def verify(secrets: list[str], cookie: str) -> str | None:
    """Verify a signed value with all secrets and return the original value."""
    encoded, sep, signature = cookie.rpartition('--')
    if not sep:
        return None
    for secret in secrets:
        if hmac.compare_digest(_hmac(secret, encoded), signature):
            try:
                return _b64decode(encoded).decode()
            except ValueError:
                return None
    return None


@cache
def _key(secret: str) -> bytes:
    return hashlib.scrypt(secret.encode(), salt=b'mojolicious.session', n=2**14, r=8, p=1, dklen=32)


def _encrypt(secret: str, value: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    encrypted = AESGCM(_key(secret)).encrypt(nonce, value.encode(), None)
    return f'{_b64encode(encrypted)}--{_b64encode(nonce)}'


def _decrypt(secrets: list[str], cookie: str) -> str | None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    encrypted, sep, nonce = cookie.partition('--')
    if not sep:
        return None
    for secret in secrets:
        try:
            return AESGCM(_key(secret)).decrypt(_b64decode(nonce), _b64decode(encrypted), None).decode()
        except (InvalidTag, ValueError):
            continue
    return None
