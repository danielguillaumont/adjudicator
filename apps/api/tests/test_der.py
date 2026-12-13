"""The DER reader and writer used for RFC 3161 timestamps."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from adjudicator import der


@given(st.integers(min_value=-(2**80), max_value=2**80))
def test_integers_round_trip(n: int) -> None:
    assert der.decode_int(der.parse(der.integer(n))) == n


@pytest.mark.parametrize(
    "dotted",
    ["1.2.840.113549.1.9.16.1.4", "2.16.840.1.101.3.4.2.1", "1.3.6.1.5.5.7.3.8", "2.999.3"],
)
def test_oids_round_trip(dotted: str) -> None:
    assert der.decode_oid(der.parse(der.oid(dotted))) == dotted


def test_known_encodings() -> None:
    # SHA-256's OID, as every RFC 3161 request carries it.
    assert der.oid("2.16.840.1.101.3.4.2.1").hex() == "0609608648016503040201"
    assert der.integer(128).hex() == "02020080"
    assert der.integer(-1).hex() == "0201ff"
    assert der.seq(der.null()).hex() == "30020500"
    assert der.tlv(der.OCTET_STRING, bytes(200))[:3].hex() == "0481c8"


def test_times() -> None:
    moment = datetime(2026, 12, 13, 7, 5, 9, tzinfo=UTC)
    assert der.decode_time(der.parse(der.generalized_time(moment))) == moment
    frac = der.parse(der.tlv(der.GENERALIZED_TIME, b"20261213070509.25Z"))
    assert der.decode_time(frac).microsecond == 250000
    assert der.decode_time(der.parse(der.tlv(der.UTC_TIME, b"261213070509Z"))) == moment


@given(st.binary(max_size=300))
def test_any_bytes_parse_or_raise_der_error(data: bytes) -> None:
    try:
        tlv = der.parse(data)
        if tlv.constructed:
            tlv.children()
    except der.DerError:
        pass


def test_refusals() -> None:
    with pytest.raises(der.DerError, match="Indefinite"):
        der.parse(bytes([0x30, 0x80, 0, 0]))
    with pytest.raises(der.DerError, match="minimal"):
        der.parse(bytes([0x04, 0x81, 0x05]) + bytes(5))
    with pytest.raises(der.DerError, match="Trailing"):
        der.parse(der.null() + b"\x00")
    with pytest.raises(der.DerError, match="Truncated"):
        der.parse(bytes([0x04, 0x05, 1]))
    deep = der.null()
    for _ in range(40):
        deep = der.seq(deep)
    tlv = der.parse(deep)
    with pytest.raises(der.DerError, match="deeply"):
        for _ in range(40):
            (tlv,) = tlv.children(depth=40)
