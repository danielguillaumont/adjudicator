"""RFC 3161 timestamp tokens: request, parse and verify offline (v3 M2, ADR 0024).

A checkpoint's ``entry_hash`` (a SHA-256 over the checkpoint entry, which commits to the
tree size, the Merkle root and the chain before it) is sent to a Time Stamping Authority
as the message imprint. Nothing else leaves the machine. The TSA's token says the hash
existed at ``genTime``; verifying it needs only the token, the hash and the TSA's root
certificate.

Verification (``verify_token``) checks, in order:
1. the response status and the CMS structure (RFC 5652 SignedData with an id-ct-TSTInfo
   payload and exactly one signer);
2. the TSTInfo message imprint (SHA-256, equal to the expected hash) and the nonce;
3. the signed attributes: content type, message digest over the TSTInfo, and the
   ESS signing-certificate binding to the signer certificate (RFC 2634 / RFC 5035);
4. the signature over the signed attributes, with the signer certificate's key;
5. the signer certificate: the time-stamping extended key usage, validity at genTime,
   and a chain to one of the trusted roots.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import ExtendedKeyUsageOID

from adjudicator import der

OID_SHA1: Final = "1.3.14.3.2.26"
OID_SHA256: Final = "2.16.840.1.101.3.4.2.1"
OID_SHA384: Final = "2.16.840.1.101.3.4.2.2"
OID_SHA512: Final = "2.16.840.1.101.3.4.2.3"
OID_SIGNED_DATA: Final = "1.2.840.113549.1.7.2"
OID_TST_INFO: Final = "1.2.840.113549.1.9.16.1.4"
OID_CONTENT_TYPE: Final = "1.2.840.113549.1.9.3"
OID_MESSAGE_DIGEST: Final = "1.2.840.113549.1.9.4"
OID_SIGNING_CERT: Final = "1.2.840.113549.1.9.16.2.12"
OID_SIGNING_CERT_V2: Final = "1.2.840.113549.1.9.16.2.47"

_HASHES: Final[dict[str, Callable[[], hashes.HashAlgorithm]]] = {
    OID_SHA1: hashes.SHA1,
    OID_SHA256: hashes.SHA256,
    OID_SHA384: hashes.SHA384,
    OID_SHA512: hashes.SHA512,
}
_RSA: Final[dict[str, Callable[[], hashes.HashAlgorithm] | None]] = {
    "1.2.840.113549.1.1.1": None,  # rsaEncryption: the digest algorithm decides
    "1.2.840.113549.1.1.11": hashes.SHA256,
    "1.2.840.113549.1.1.12": hashes.SHA384,
    "1.2.840.113549.1.1.13": hashes.SHA512,
}
_ECDSA: Final[dict[str, Callable[[], hashes.HashAlgorithm]]] = {
    "1.2.840.10045.4.3.2": hashes.SHA256,
    "1.2.840.10045.4.3.3": hashes.SHA384,
    "1.2.840.10045.4.3.4": hashes.SHA512,
}
OID_ED25519: Final = "1.3.101.112"
_STATUS: Final = {
    2: "the TSA rejected the request",
    3: "the TSA is waiting (not supported here)",
    4: "the TSA revoked a previous token",
    5: "the TSA revoked its certificate",
}
MAX_RESPONSE_BYTES: Final = 64 * 1024
_OTHER_CERT: Final = "The token's signing-certificate attribute names another certificate."
MAX_CHAIN: Final = 8


class TimestampError(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedTimestamp:
    gen_time: datetime
    serial: int
    policy: str
    nonce: int | None
    tsa: str
    hashed_message: bytes


def new_nonce() -> int:
    return secrets.randbits(63)


def build_request(digest: bytes, nonce: int) -> bytes:
    """A DER TimeStampReq for a SHA-256 ``digest`` (RFC 3161 §2.4.1), asking for the cert."""
    if len(digest) != 32:
        raise TimestampError("The message imprint must be a SHA-256 hash (32 bytes).")
    imprint = der.seq(der.seq(der.oid(OID_SHA256), der.null()), der.octets(digest))
    return der.seq(der.integer(1), imprint, der.integer(nonce), der.boolean(True))


def token_from_response(data: bytes) -> bytes:
    """The TimeStampToken (CMS ContentInfo, DER) from a TimeStampResp."""
    if len(data) > MAX_RESPONSE_BYTES:
        raise TimestampError("The TSA's response is too large.")
    try:
        resp = der.parse(data).children()
        status = der.decode_int(der.expect(resp[0], der.SEQUENCE, "PKIStatusInfo").children()[0])
    except (der.DerError, IndexError) as error:
        raise TimestampError(f"The TSA's response isn't a timestamp response ({error}).") from None
    if status not in (0, 1):
        raise TimestampError(f"No timestamp: {_STATUS.get(status, f'status {status}')}.")
    if len(resp) < 2:
        raise TimestampError("The TSA granted the request but sent no token.")
    return resp[1].raw


# ------------------------------------------------------------------ parsing


@dataclass(frozen=True)
class _Token:
    tst_info: bytes
    certificates: tuple[x509.Certificate, ...]
    sid: der.Tlv
    digest_oid: str
    signed_attrs: der.Tlv
    signature_oid: str
    signature: bytes


def _alg_oid(tlv: der.Tlv) -> str:
    return der.decode_oid(der.expect(tlv, der.SEQUENCE, "an AlgorithmIdentifier").children()[0])


def _parse_token(token: bytes) -> _Token:
    try:
        info = der.parse(token).children()
        if der.decode_oid(info[0]) != OID_SIGNED_DATA:
            raise TimestampError("The token isn't CMS SignedData.")
        (signed_data,) = info[1].children()
        parts = signed_data.children()
        encap = der.expect(parts[2], der.SEQUENCE, "EncapsulatedContentInfo").children()
        if der.decode_oid(encap[0]) != OID_TST_INFO:
            raise TimestampError("The token's content isn't a TSTInfo.")
        (econtent,) = encap[1].children()
        tst_info = der.expect(econtent, der.OCTET_STRING, "the TSTInfo").value
        certificates: list[x509.Certificate] = []
        signer_infos: der.Tlv | None = None
        for item in parts[3:]:
            if item.tag == 0xA0:
                for cert in item.children():
                    if cert.tag == der.SEQUENCE:
                        certificates.append(x509.load_der_x509_certificate(cert.raw))
            elif item.tag == der.SET:
                signer_infos = item
        if signer_infos is None:
            raise TimestampError("The token has no signer.")
        signers = signer_infos.children()
        if len(signers) != 1:
            raise TimestampError("A timestamp token must have exactly one signer.")
        fields = signers[0].children()
        sid, digest_alg = fields[1], fields[2]
        rest = fields[3:]
        if not rest or rest[0].tag != 0xA0:
            raise TimestampError("The signer has no signed attributes.")
        return _Token(
            tst_info=tst_info,
            certificates=tuple(certificates),
            sid=sid,
            digest_oid=_alg_oid(digest_alg),
            signed_attrs=rest[0],
            signature_oid=_alg_oid(rest[1]),
            signature=der.expect(rest[2], der.OCTET_STRING, "the signature").value,
        )
    except (der.DerError, IndexError, ValueError) as error:
        if isinstance(error, TimestampError):
            raise
        raise TimestampError(f"The token is malformed ({error}).") from None


@dataclass(frozen=True)
class _TstInfo:
    policy: str
    hash_oid: str
    hashed_message: bytes
    serial: int
    gen_time: datetime
    nonce: int | None


def _parse_tst_info(data: bytes) -> _TstInfo:
    try:
        fields = der.parse(data).children()
        if der.decode_int(fields[0]) != 1:
            raise TimestampError("Unsupported TSTInfo version.")
        imprint = fields[2].children()
        nonce: int | None = None
        for extra in fields[5:]:
            if extra.tag == der.INTEGER:
                nonce = der.decode_int(extra)
        return _TstInfo(
            policy=der.decode_oid(fields[1]),
            hash_oid=_alg_oid(imprint[0]),
            hashed_message=der.expect(imprint[1], der.OCTET_STRING, "the hashed message").value,
            serial=der.decode_int(fields[3]),
            gen_time=der.decode_time(fields[4]),
            nonce=nonce,
        )
    except (der.DerError, IndexError, ValueError) as error:
        if isinstance(error, TimestampError):
            raise
        raise TimestampError(f"The TSTInfo is malformed ({error}).") from None


def _attributes(signed_attrs: der.Tlv) -> dict[str, der.Tlv]:
    found: dict[str, der.Tlv] = {}
    for attr in signed_attrs.children():
        oid_tlv, values = attr.children()
        (value,) = values.children()
        found[der.decode_oid(oid_tlv)] = value
    return found


# ------------------------------------------------------------------ checking


def _digest(oid: str, data: bytes) -> bytes:
    algorithm = _HASHES.get(oid)
    if algorithm is None:
        raise TimestampError(f"Unsupported digest algorithm {oid}.")
    h = hashes.Hash(algorithm())
    h.update(data)
    return h.finalize()


def _signer_cert(token: _Token, pool: Sequence[x509.Certificate]) -> x509.Certificate:
    candidates = list(token.certificates) + list(pool)
    if token.sid.tag == der.SEQUENCE:
        issuer, serial = token.sid.children()
        number = der.decode_int(serial)
        for cert in candidates:
            if cert.serial_number == number and cert.issuer.public_bytes() == issuer.raw:
                return cert
    elif token.sid.tag == 0x80:
        for cert in candidates:
            try:
                ski = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
            except x509.ExtensionNotFound:
                continue
            if ski.value.digest == token.sid.value:
                return cert
    raise TimestampError(
        "The TSA's signing certificate isn't in the token or the trusted chain file."
    )


def _check_signature(token: _Token, cert: x509.Certificate) -> None:
    signed = bytes([der.SET]) + token.signed_attrs.raw[1:]
    key = cert.public_key()
    digest_alg = _HASHES.get(token.digest_oid)
    try:
        if token.signature_oid in _RSA and isinstance(key, rsa.RSAPublicKey):
            chosen = _RSA[token.signature_oid] or digest_alg
            if chosen is None:
                raise TimestampError("Unsupported digest algorithm.")
            key.verify(token.signature, signed, padding.PKCS1v15(), chosen())
        elif token.signature_oid in _ECDSA and isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(token.signature, signed, ec.ECDSA(_ECDSA[token.signature_oid]()))
        elif token.signature_oid == OID_ED25519 and isinstance(key, ed25519.Ed25519PublicKey):
            key.verify(token.signature, signed)
        else:
            raise TimestampError(f"Unsupported signature algorithm {token.signature_oid}.")
    except InvalidSignature:
        raise TimestampError("The TSA's signature doesn't verify.") from None


def _check_ess(attrs: dict[str, der.Tlv], cert: x509.Certificate) -> None:
    """The signing-certificate attribute must name the signer certificate's hash."""
    cert_der = cert.public_bytes(Encoding.DER)
    if OID_SIGNING_CERT_V2 in attrs:
        first = attrs[OID_SIGNING_CERT_V2].children()[0].children()[0].children()
        hash_oid = OID_SHA256
        if first[0].tag == der.SEQUENCE:
            hash_oid = _alg_oid(first[0])
            first = first[1:]
        expected = der.expect(first[0], der.OCTET_STRING, "an ESSCertIDv2 hash").value
        if _digest(hash_oid, cert_der) != expected:
            raise TimestampError(
                "The token's signing-certificate attribute names another certificate."
            )
        return
    if OID_SIGNING_CERT in attrs:
        first = attrs[OID_SIGNING_CERT].children()[0].children()[0].children()
        expected = der.expect(first[0], der.OCTET_STRING, "an ESSCertID hash").value
        if hashlib.sha1(cert_der, usedforsecurity=False).digest() != expected:
            raise TimestampError(
                "The token's signing-certificate attribute names another certificate."
            )
        return
    raise TimestampError("The token has no signing-certificate attribute (RFC 3161 requires one).")


def _valid_at(cert: x509.Certificate, moment: datetime) -> bool:
    return cert.not_valid_before_utc <= moment <= cert.not_valid_after_utc


def _check_chain(
    cert: x509.Certificate,
    pool: Sequence[x509.Certificate],
    roots: Sequence[x509.Certificate],
    at: datetime,
) -> str:
    try:
        usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        raise TimestampError("The TSA's certificate isn't for time-stamping.") from None
    if ExtendedKeyUsageOID.TIME_STAMPING not in usage:
        raise TimestampError("The TSA's certificate isn't for time-stamping.")
    root_prints = {r.fingerprint(hashes.SHA256()) for r in roots}
    current = cert
    for _ in range(MAX_CHAIN):
        if not _valid_at(current, at):
            raise TimestampError(
                f"A certificate in the TSA's chain wasn't valid at {at.isoformat()}."
            )
        if current.fingerprint(hashes.SHA256()) in root_prints:
            return _name(cert)
        issuers = [c for c in [*roots, *pool] if c.subject == current.issuer and c is not current]
        for issuer in issuers:
            try:
                current.verify_directly_issued_by(issuer)
            except (ValueError, TypeError, InvalidSignature):
                continue
            current = issuer
            break
        else:
            raise TimestampError("The TSA's certificate doesn't chain to a trusted root.")
    raise TimestampError("The TSA's certificate chain is too long.")


def _name(cert: x509.Certificate) -> str:
    names = cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    value = names[0].value if names else cert.subject.rfc4514_string()
    return str(value)[:200]


def verify_token(
    token: bytes,
    *,
    digest: bytes,
    roots: Sequence[x509.Certificate],
    nonce: int | None = None,
    extra_certs: Sequence[x509.Certificate] = (),
) -> VerifiedTimestamp:
    """Verify a TimeStampToken offline. Raises ``TimestampError`` with the reason."""
    if not roots:
        raise TimestampError("No trusted TSA root is configured (ADJ_TSA_ROOTS).")
    parsed = _parse_token(token)
    tst = _parse_tst_info(parsed.tst_info)
    if tst.hash_oid != OID_SHA256 or tst.hashed_message != digest:
        raise TimestampError("The token is for a different hash.")
    if nonce is not None and tst.nonce != nonce:
        raise TimestampError("The token's nonce doesn't match the request.")
    try:
        attrs = _attributes(parsed.signed_attrs)
        if der.decode_oid(attrs[OID_CONTENT_TYPE]) != OID_TST_INFO:
            raise TimestampError("The signed content type isn't TSTInfo.")
        if attrs[OID_MESSAGE_DIGEST].value != _digest(parsed.digest_oid, parsed.tst_info):
            raise TimestampError("The signed message digest doesn't match the TSTInfo.")
        cert = _signer_cert(parsed, extra_certs)
        _check_ess(attrs, cert)
    except (KeyError, IndexError, ValueError, der.DerError) as error:
        if isinstance(error, TimestampError):
            raise
        raise TimestampError(f"The token's signed attributes are malformed ({error}).") from None
    _check_signature(parsed, cert)
    tsa = _check_chain(cert, [*parsed.certificates, *extra_certs], roots, tst.gen_time)
    return VerifiedTimestamp(
        gen_time=tst.gen_time,
        serial=tst.serial,
        policy=tst.policy,
        nonce=tst.nonce,
        tsa=tsa,
        hashed_message=tst.hashed_message,
    )


_BEGIN: Final = b"-----BEGIN CERTIFICATE-----"
_END: Final = b"-----END CERTIFICATE-----"


def load_certificates(pem: bytes) -> list[x509.Certificate]:
    """Every certificate in a PEM bundle; text around the blocks (as many CAs publish
    it) is ignored."""
    found: list[x509.Certificate] = []
    start = pem.find(_BEGIN)
    while start != -1:
        end = pem.find(_END, start)
        if end == -1:
            break
        found.append(x509.load_pem_x509_certificate(pem[start : end + len(_END)]))
        start = pem.find(_BEGIN, end)
    if not found:
        raise TimestampError("No certificate found in the PEM file.")
    return found
