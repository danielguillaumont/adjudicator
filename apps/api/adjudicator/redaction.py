"""Redact identities from check details before they are stored. Pure.

UPNs and email addresses, object IDs (GUIDs) and IP addresses are replaced
with stable tokens derived from a per-tenant salt:

    breakglass-01@harbourline.example  ->  user-3f9a0c1d2e4b
    6f1c9d4e-2b7a-4c3e-9a51-7d0e8b2f4c61 ->  id-8a71c0d94e2f
    203.0.113.10/24                    ->  ip-0b4e7d2a9c13/24

The same value always gives the same token within a tenant, so "the same
user failed twice" stays visible, but the token cannot be reversed without
the salt, and different tenants get different tokens. Input here is plain
text (HTML is stripped first by ``parsers.html_text``), so regular expressions
are safe to use.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
from typing import Any, Final

TOKEN_HEX: Final = 12

_EMAIL: Final = re.compile(r"(?<![\w.+'-])[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_GUID: Final = re.compile(
    r"(?<![0-9A-Fa-f-])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
    r"(?![0-9A-Fa-f-])"
)
_IPV4: Final = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(/\d{1,2})?(?!\w|\.\d)")
_IPV6: Final = re.compile(
    r"(?<![\w:.])((?:[0-9A-Fa-f]{0,4}:){2,7}(?:[0-9A-Fa-f]{0,4}|\d{1,3}(?:\.\d{1,3}){3}))"
    r"(/\d{1,3})?(?![\w:])"
)


def token(kind: str, value: str, salt: str) -> str:
    """Stable, salted token for ``value``. ``kind`` is ``user``, ``id`` or ``ip``."""
    digest = hmac.new(salt.encode("utf-8"), f"{kind}:{value.lower()}".encode(), hashlib.sha256)
    return f"{kind}-{digest.hexdigest()[:TOKEN_HEX]}"


def _ip_token(match: re.Match[str], salt: str) -> str:
    address, prefix = match.group(1), match.group(2) or ""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return match.group(0)
    return token("ip", parsed.compressed, salt) + prefix


def redact(text: str, salt: str) -> str:
    """Replace every UPN/email, GUID and IP address in ``text`` with a token."""
    if not text:
        return text
    if not salt:
        raise ValueError("A redaction salt is required.")
    text = _EMAIL.sub(lambda m: token("user", m.group(0), salt), text)
    text = _GUID.sub(lambda m: token("id", m.group(0), salt), text)
    text = _IPV4.sub(lambda m: _ip_token(m, salt), text)
    return _IPV6.sub(lambda m: _ip_token(m, salt), text)


def redact_value(value: Any, salt: str) -> Any:
    """Redact every string inside a JSON-like value (dict keys included)."""
    if isinstance(value, str):
        return redact(value, salt)
    if isinstance(value, list):
        return [redact_value(item, salt) for item in value]
    if isinstance(value, dict):
        return {redact(str(k), salt): redact_value(v, salt) for k, v in value.items()}
    return value


def scrub_title(text: str) -> str:
    """Remove UPNs/emails and GUIDs from a check title before it's stored.

    Check titles are shared by every tenant, so a per-tenant salted token doesn't fit:
    identities are replaced with a plain placeholder. IP-like text is left alone,
    because control IDs such as ``5.2.2.1`` look like addresses.
    """
    if not text:
        return text
    text = _EMAIL.sub("[user]", text)
    return _GUID.sub("[id]", text)
