"""Content fingerprinting and canonical JSON. Pure: no FastAPI, no database.

Ported from the original source-fingerprinting pattern: every stored source is
identified by its SHA-256 so later reads can prove it has not changed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from typing import Any

HEX_SHA256_LENGTH = 64


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_chunks(chunks: Iterable[bytes]) -> str:
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


def canonical_json(value: Any) -> str:
    """Deterministic JSON: sorted keys, no whitespace, UTF-8 preserved.

    Floats are rejected because their text form is not stable across platforms;
    store numbers as integers or strings instead.
    """
    _reject_floats(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def fingerprint(value: Any) -> str:
    """SHA-256 of the canonical JSON form of ``value``."""
    return sha256_bytes(canonical_bytes(value))


def is_sha256(value: str) -> bool:
    return len(value) == HEX_SHA256_LENGTH and all(c in "0123456789abcdef" for c in value)


def _reject_floats(value: Any) -> None:
    if isinstance(value, float):
        raise TypeError("Floats are not allowed in canonical JSON; use int or str.")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Canonical JSON object keys must be strings.")
            _reject_floats(item)
    elif isinstance(value, list | tuple):
        for item in value:
            _reject_floats(item)
