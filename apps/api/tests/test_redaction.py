"""Redaction replaces identities with stable salted tokens (BUILD_PLAN.md Phase 2)."""

from __future__ import annotations

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from adjudicator.redaction import redact, redact_value, token

SALT = "a" * 64
OTHER = "b" * 64


def test_upns_emails_guids_and_ips_become_tokens() -> None:
    text = (
        "breakglass-01@harbourline.example (6F1C9D4E-2B7A-4C3E-9A51-7D0E8B2F4C61) signed in from "
        "203.0.113.10 and 2001:db8:4a::25, location 198.51.100.0/24. "
        "Owner: o'neil@harbourline.example"
    )
    out = redact(text, SALT)
    assert "@" not in out and "harbourline.example" not in out
    assert "6F1C9D4E" not in out.upper().replace("ID-", "")
    assert "203.0.113.10" not in out and "2001:db8" not in out and "198.51.100.0" not in out
    assert re.search(r"user-[0-9a-f]{12} \(id-[0-9a-f]{12}\) signed in from ip-[0-9a-f]{12} ", out)
    assert re.search(r"location ip-[0-9a-f]{12}/24\.", out)
    assert out.count("user-") == 2


def test_tokens_are_stable_case_insensitive_and_per_tenant() -> None:
    a = redact("Admin@Harbourline.example", SALT)
    assert a == redact("admin@harbourline.example", SALT)
    assert a != redact("admin@harbourline.example", OTHER)
    assert token("user", "x@y.example", SALT) == token("user", "X@Y.EXAMPLE", SALT)


@pytest.mark.parametrize(
    "text",
    [
        "ScubaGear 2.0.0 ran at 06:00:12 for 00:00:00.250",
        "Version 1.2.3.4.5 and ratio 10:1",
        "MS.AAD.3.2v2 requirement met",
        "999.1.1.1 is not an address",
        "",
    ],
)
def test_non_identities_are_left_alone(text: str) -> None:
    assert redact(text, SALT) == text


@pytest.mark.parametrize(
    "text",
    [
        "Connection failed from 198.51.100.24.",
        "Hosts: 192.0.2.1, 192.0.2.2; and (203.0.113.9)",
        "Seen at 203.0.113.7:443",
        "Contact a@harbourline.example.",
    ],
)
def test_identities_at_punctuation_are_tokenised(text: str) -> None:
    out = redact(text, SALT)
    assert not re.search(r"\d+\.\d+\.\d+\.\d+", out) and "@" not in out, out


def test_ipv4_mapped_and_compressed_ipv6_are_tokenised() -> None:
    out = redact("from ::ffff:192.0.2.1 and fe80::1", SALT)
    assert "192.0.2.1" not in out and "fe80" not in out


def test_nested_values_and_missing_salt() -> None:
    value = {"owner": ["a@harbourline.example"], "count": 2, "b@harbourline.example": None}
    out = redact_value(value, SALT)
    assert "@" not in str(out) and out["count"] == 2
    with pytest.raises(ValueError, match="salt"):
        redact("a@harbourline.example", "")


local = st.from_regex(r"[a-z][a-z0-9._-]{0,15}", fullmatch=True)
emails = st.builds(
    lambda user, host: f"{user}@{host}.example",
    local,
    st.from_regex(r"[a-z]{2,10}", fullmatch=True),
)
noise = st.text(alphabet=st.characters(codec="utf-8", exclude_characters="@"), max_size=30)


@settings(max_examples=300, deadline=None)
@given(st.lists(st.tuples(noise, emails), min_size=1, max_size=5), noise)
def test_no_email_survives(parts: list[tuple[str, str]], tail: str) -> None:
    text = " ".join(f"{n} {e}" for n, e in parts) + " " + tail
    out = redact(text, SALT)
    for _, email in parts:
        assert email not in out
    assert "@" not in out
