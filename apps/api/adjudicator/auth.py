"""Owner login and ingest-token primitives. Pure: no FastAPI, no database.

* Passwords and ingest-token secrets are hashed with Argon2id (argon2-cffi
  defaults, RFC 9106 low-memory profile). Plain values are never stored or logged.
* Session cookies are 256-bit random values; only their SHA-256 is stored.
* Ingest tokens look like ``adj_ingest_<lookup>_<secret>``. The lookup part
  finds the row, so a wrong token costs one Argon2 verification at most.
* ``LoginThrottle`` limits failed sign-ins per client and overall.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

SESSION_COOKIE: Final = "adj_session"
CSRF_COOKIE: Final = "adj_csrf"
CSRF_HEADER: Final = "X-CSRF-Token"
INGEST_PREFIX: Final = "adj_ingest_"
INGEST_SCOPE: Final = "runs:write"
MIN_PASSWORD_LENGTH: Final = 12
MAX_PASSWORD_LENGTH: Final = 1024

_TOKEN_SHAPE: Final = re.compile(r"^adj_ingest_([0-9a-f]{12})_([A-Za-z0-9_-]{43})$")
_hasher: Final = PasswordHasher()


def hash_secret(secret: str) -> str:
    """An Argon2id hash of a password or token secret."""
    return _hasher.hash(secret)


def verify_secret(stored_hash: str, secret: str) -> bool:
    """True when ``secret`` matches. Never raises for a wrong or malformed value."""
    try:
        return _hasher.verify(stored_hash, secret)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


# A fixed hash to verify against when the account doesn't exist, so a wrong
# username takes as long as a wrong password.
_DUMMY_HASH: Final = _hasher.hash(secrets.token_urlsafe(16))


def burn_verification(secret: str) -> None:
    verify_secret(_DUMMY_HASH, secret)


def password_problem(password: str) -> str | None:
    """Why a new owner password is refused, or None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Use at most {MAX_PASSWORD_LENGTH} characters."
    if password.strip() != password:
        return "The password can't start or end with spaces."
    return None


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def session_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def same_token(expected: str, presented: str | None) -> bool:
    """Constant-time comparison; a missing value never matches."""
    if not presented:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), presented.encode("utf-8"))


@dataclass(frozen=True)
class NewIngestToken:
    token: str  # shown once, never stored
    lookup: str
    secret_hash: str


def new_ingest_token() -> NewIngestToken:
    lookup = secrets.token_hex(6)
    secret = secrets.token_urlsafe(32)
    return NewIngestToken(f"{INGEST_PREFIX}{lookup}_{secret}", lookup, hash_secret(secret))


def parse_ingest_token(value: str | None) -> tuple[str, str] | None:
    """``(lookup, secret)`` from an ``Authorization: Bearer`` value, or None."""
    if not value:
        return None
    scheme, _, token = value.strip().partition(" ")
    if scheme.lower() != "bearer":
        return None
    match = _TOKEN_SHAPE.match(token.strip())
    return (match.group(1), match.group(2)) if match else None


def looks_like_ingest_token(authorization: str | None) -> bool:
    """True for any bearer value with the ingest-token prefix (valid or not)."""
    if not authorization:
        return False
    scheme, _, token = authorization.strip().partition(" ")
    return scheme.lower() == "bearer" and token.strip().startswith(INGEST_PREFIX)


class LoginThrottle:
    """Failed sign-ins: at most ``per_client`` per client and ``overall`` in total
    within ``window`` seconds. A success clears that client's failures."""

    def __init__(
        self,
        *,
        per_client: int = 5,
        overall: int = 50,
        window: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_client = per_client
        self.overall = overall
        self.window = window
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()
        self._lock = threading.Lock()

    def _trim(self, times: deque[float], now: float) -> None:
        while times and times[0] <= now - self.window:
            times.popleft()

    def retry_after(self, client: str) -> int:
        """Seconds to wait before another attempt is allowed, or 0."""
        with self._lock:
            now = self._clock()
            self._trim(self._all, now)
            mine = self._failures.get(client, deque())
            self._trim(mine, now)
            waits = []
            if len(mine) >= self.per_client:
                waits.append(mine[0] + self.window - now)
            if len(self._all) >= self.overall:
                waits.append(self._all[0] + self.window - now)
            return max(1, int(max(waits)) + 1) if waits else 0

    def failed(self, client: str) -> None:
        with self._lock:
            now = self._clock()
            self._failures.setdefault(client, deque()).append(now)
            self._all.append(now)

    def succeeded(self, client: str) -> None:
        with self._lock:
            self._failures.pop(client, None)
