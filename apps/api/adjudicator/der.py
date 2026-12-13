"""A small DER reader and writer for RFC 3161 timestamps. Pure, standard library only.

Enough of ASN.1's Distinguished Encoding Rules to build a TimeStampReq and to read a
TimeStampResp, its CMS SignedData and TSTInfo (RFC 3161, RFC 5652). Indefinite lengths
(BER) are refused: RFC 3161 requires DER for the signed parts. Lengths are bounded by the
input, so malformed data raises ``DerError`` rather than looping or over-reading.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

INTEGER: Final = 0x02
BIT_STRING: Final = 0x03
OCTET_STRING: Final = 0x04
NULL: Final = 0x05
OID: Final = 0x06
UTF8_STRING: Final = 0x0C
SEQUENCE: Final = 0x30
SET: Final = 0x31
UTC_TIME: Final = 0x17
GENERALIZED_TIME: Final = 0x18
BOOLEAN: Final = 0x01
MAX_DEPTH: Final = 32


class DerError(ValueError):
    pass


@dataclass(frozen=True)
class Tlv:
    tag: int
    value: bytes
    raw: bytes

    @property
    def constructed(self) -> bool:
        return bool(self.tag & 0x20)

    def context(self) -> int | None:
        """The number of a context-specific tag ([0], [1], …), else None."""
        return self.tag & 0x1F if self.tag & 0xC0 == 0x80 else None

    def children(self, depth: int = 0) -> list[Tlv]:
        if not self.constructed:
            raise DerError("Expected a constructed value.")
        return list(iterate(self.value, depth + 1))


def read(data: bytes, offset: int = 0) -> tuple[Tlv, int]:
    """One TLV at ``offset``; returns it and the offset after it."""
    if offset + 2 > len(data):
        raise DerError("Truncated: no room for a tag and length.")
    tag = data[offset]
    if tag & 0x1F == 0x1F:
        raise DerError("High tag numbers aren't used here.")
    first = data[offset + 1]
    pos = offset + 2
    if first < 0x80:
        length = first
    elif first == 0x80:
        raise DerError("Indefinite length (BER) isn't DER.")
    else:
        count = first & 0x7F
        if count > 4 or pos + count > len(data):
            raise DerError("Bad length.")
        length = int.from_bytes(data[pos : pos + count], "big")
        if (count > 1 and data[pos] == 0) or length < 0x80:
            raise DerError("Length isn't minimal (not DER).")
        pos += count
    end = pos + length
    if end > len(data):
        raise DerError("Truncated value.")
    return Tlv(tag, data[pos:end], data[offset:end]), end


def parse(data: bytes) -> Tlv:
    """Exactly one TLV, with nothing after it."""
    tlv, end = read(data)
    if end != len(data):
        raise DerError("Trailing data after the value.")
    return tlv


def iterate(data: bytes, depth: int = 0) -> Iterator[Tlv]:
    if depth > MAX_DEPTH:
        raise DerError("Nested too deeply.")
    offset = 0
    while offset < len(data):
        tlv, offset = read(data, offset)
        yield tlv


def expect(tlv: Tlv, tag: int, what: str) -> Tlv:
    if tlv.tag != tag:
        raise DerError(f"Expected {what}.")
    return tlv


# ------------------------------------------------------------------ decoding


def decode_int(tlv: Tlv) -> int:
    expect(tlv, INTEGER, "an INTEGER")
    if not tlv.value:
        raise DerError("Empty INTEGER.")
    return int.from_bytes(tlv.value, "big", signed=True)


def decode_oid(tlv: Tlv) -> str:
    expect(tlv, OID, "an OBJECT IDENTIFIER")
    body = tlv.value
    if not body:
        raise DerError("Empty OID.")
    parts: list[int] = []
    value = 0
    for byte in body:
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(value)
            value = 0
    if body[-1] & 0x80:
        raise DerError("Truncated OID.")
    first = parts[0]
    head = [min(first // 40, 2), first - 40 * min(first // 40, 2)]
    return ".".join(str(p) for p in head + parts[1:])


def decode_time(tlv: Tlv) -> datetime:
    text = tlv.value.decode("ascii", errors="strict")
    if tlv.tag == GENERALIZED_TIME:
        if not text.endswith("Z"):
            raise DerError("GeneralizedTime must be UTC (Z).")
        main, _, fraction = text[:-1].partition(".")
        moment = datetime.strptime(main, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        if fraction:
            moment = moment.replace(microsecond=int(fraction[:6].ljust(6, "0")))
        return moment
    if tlv.tag == UTC_TIME:
        return datetime.strptime(text, "%y%m%d%H%M%SZ").replace(tzinfo=UTC)
    raise DerError("Expected a time.")


def decode_bool(tlv: Tlv) -> bool:
    expect(tlv, BOOLEAN, "a BOOLEAN")
    return tlv.value != b"\x00"


# ------------------------------------------------------------------ encoding


def _length(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    body = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(body)]) + body


def tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _length(len(value)) + value


def seq(*items: bytes) -> bytes:
    return tlv(SEQUENCE, b"".join(items))


def set_of(*items: bytes) -> bytes:
    """A DER SET OF: elements sorted by their encodings."""
    return tlv(SET, b"".join(sorted(items)))


def integer(n: int) -> bytes:
    length = max(1, (n.bit_length() + 8) // 8)
    return tlv(INTEGER, n.to_bytes(length, "big", signed=True))


def oid(dotted: str) -> bytes:
    parts = [int(p) for p in dotted.split(".")]
    body = bytearray()
    for number in [40 * parts[0] + parts[1], *parts[2:]]:
        chunk = [number & 0x7F]
        number >>= 7
        while number:
            chunk.append(0x80 | (number & 0x7F))
            number >>= 7
        body.extend(reversed(chunk))
    return tlv(OID, bytes(body))


def octets(value: bytes) -> bytes:
    return tlv(OCTET_STRING, value)


def null() -> bytes:
    return tlv(NULL, b"")


def boolean(value: bool) -> bytes:
    return tlv(BOOLEAN, b"\xff" if value else b"\x00")


def generalized_time(moment: datetime) -> bytes:
    return tlv(GENERALIZED_TIME, moment.astimezone(UTC).strftime("%Y%m%d%H%M%SZ").encode())


def context(number: int, content: bytes, *, constructed: bool = True) -> bytes:
    return tlv(0x80 | (0x20 if constructed else 0) | number, content)
