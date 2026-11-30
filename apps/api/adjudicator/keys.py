"""The ledger signing key (Ed25519).

Generated locally on first use at ``<data_dir>/keys/ledger-ed25519.pem`` with
owner-only permissions (0600). The private key is never logged, never sent
anywhere and never exported; exports carry only the public key. If the ledger
already has entries and the key is missing, nothing is regenerated: a new key
would silently orphan every existing signature.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

KEY_DIR: Final = "keys"
PRIVATE_KEY_FILE: Final = "ledger-ed25519.pem"
PUBLIC_KEY_FILE: Final = "ledger-ed25519.pub.pem"


class SigningKeyMissing(RuntimeError):
    """The ledger has entries but its signing key is gone. The message is safe to show."""


@dataclass(frozen=True)
class SigningKey:
    private: Ed25519PrivateKey

    def __repr__(self) -> str:  # never print key material
        return f"SigningKey(key_id={self.key_id!r})"

    @property
    def public(self) -> Ed25519PublicKey:
        return self.private.public_key()

    @property
    def key_id(self) -> str:
        return public_key_id(self.public)

    def sign_hex(self, message: bytes) -> str:
        return self.private.sign(message).hex()


def public_key_pem(key: Ed25519PublicKey) -> str:
    return key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")


def public_key_id(key: Ed25519PublicKey) -> str:
    """First 16 hex chars of the SHA-256 of the raw public key."""
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def load_public_key(pem: str) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(pem.encode("ascii"))
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("The public key is not an Ed25519 key.")
    return key


def verify_hex(key: Ed25519PublicKey, signature_hex: str, message: bytes) -> bool:
    try:
        key.verify(bytes.fromhex(signature_hex), message)
    except (InvalidSignature, ValueError):
        return False
    return True


def key_paths(data_dir: Path) -> tuple[Path, Path]:
    folder = data_dir / KEY_DIR
    return folder / PRIVATE_KEY_FILE, folder / PUBLIC_KEY_FILE


def _write_owner_only(path: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(path, 0o600)


SHEET_SECRET_FILE: Final = "review-sheets.key"  # noqa: S105  # nosec B105 - a file name


def load_or_create_secret(data_dir: Path, name: str = SHEET_SECRET_FILE) -> bytes:
    """A 32-byte local secret (0600), created on first use. Never logged or exported.

    Used to derive per-campaign HMAC keys for offline reviewer sheets. Losing it
    only means sheets exported before can't be imported; nothing else depends on it.
    """
    path = data_dir / KEY_DIR / name
    if path.exists():
        data = path.read_bytes()
        if len(data) != 32:
            raise SigningKeyMissing(f"{path} is damaged. Delete it to create a new one.")
        return data
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path.parent, 0o700)
    secret = os.urandom(32)
    try:
        _write_owner_only(path, secret)
    except FileExistsError:  # created concurrently
        return path.read_bytes()
    return secret


_CACHE: dict[Path, tuple[float, SigningKey]] = {}


def load_or_create(data_dir: Path, *, ledger_has_entries: bool) -> SigningKey:
    """Load the signing key, creating it only when the ledger is still empty."""
    private_path, public_path = key_paths(data_dir)
    if private_path.exists():
        mtime = private_path.stat().st_mtime
        cached = _CACHE.get(private_path)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise SigningKeyMissing(f"{private_path} is not an Ed25519 private key.")
        loaded = SigningKey(key)
        _CACHE[private_path] = (mtime, loaded)
        return loaded
    if ledger_has_entries:
        raise SigningKeyMissing(
            f"The ledger signing key is missing ({private_path}). Restore data/keys from a "
            "backup; a new key can't sign for existing entries."
        )
    private_path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):  # best effort on platforms without modes
        os.chmod(private_path.parent, 0o700)
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    _write_owner_only(private_path, pem)
    public_path.write_text(public_key_pem(key.public_key()), encoding="ascii")
    return SigningKey(key)


def fingerprint_for_display(key: Ed25519PublicKey) -> str:
    """Short, human-checkable form of the public key (base64 of the raw bytes)."""
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")
