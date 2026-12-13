"""A fictional, in-process Time Stamping Authority for tests and the demo (ADR 0024).

It answers real RFC 3161 requests with real tokens (CMS SignedData over a TSTInfo,
ECDSA P-256, ESS signing-certificate-v2), signed by "Adjudicator Demo TSA (fictional)"
under "Adjudicator Demo Root (fictional)". Its keys are made on first use and kept in
``data/demo-tsa/`` (owner-only, never committed). It never listens on the network and is
never trusted unless its root is configured, or the demo uses it explicitly.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from adjudicator import der
from adjudicator import timestamps as ts

ROOT_NAME: Final = "Adjudicator Demo Root (fictional)"
TSA_NAME: Final = "Adjudicator Demo TSA (fictional)"
POLICY: Final = "1.3.6.1.4.1.99999.3161.1"  # a fictional policy OID under an example arc
OID_ECDSA_SHA256: Final = "1.2.840.10045.4.3.2"
FOLDER: Final = "demo-tsa"


@dataclass(frozen=True)
class DemoTsa:
    root: x509.Certificate
    cert: x509.Certificate
    key: ec.EllipticCurvePrivateKey

    def root_pem(self) -> bytes:
        return self.root.public_bytes(serialization.Encoding.PEM)

    def respond(self, request: bytes, *, at: datetime | None = None, serial: int = 1) -> bytes:
        """A granted TimeStampResp for a DER TimeStampReq."""
        fields = der.parse(request).children()
        imprint = fields[1]
        nonce = next((der.decode_int(f) for f in fields[2:] if f.tag == der.INTEGER), None)
        moment = (at or datetime.now(UTC)).replace(microsecond=0)
        tst_items = [
            der.integer(1),
            der.oid(POLICY),
            imprint.raw,
            der.integer(serial),
            der.generalized_time(moment),
        ]
        if nonce is not None:
            tst_items.append(der.integer(nonce))
        tst_info = der.seq(*tst_items)
        cert_der = self.cert.public_bytes(serialization.Encoding.DER)
        ess = der.seq(der.seq(der.seq(der.octets(hashlib.sha256(cert_der).digest()))))
        attrs = [
            der.seq(der.oid(ts.OID_CONTENT_TYPE), der.set_of(der.oid(ts.OID_TST_INFO))),
            der.seq(
                der.oid(ts.OID_MESSAGE_DIGEST),
                der.set_of(der.octets(hashlib.sha256(tst_info).digest())),
            ),
            der.seq(der.oid(ts.OID_SIGNING_CERT_V2), der.set_of(ess)),
        ]
        signed_attrs = der.set_of(*attrs)
        signature = self.key.sign(signed_attrs, ec.ECDSA(hashes.SHA256()))
        issuer = self.cert.issuer.public_bytes()
        signer_info = der.seq(
            der.integer(1),
            der.seq(issuer, der.integer(self.cert.serial_number)),
            der.seq(der.oid(ts.OID_SHA256), der.null()),
            der.context(0, der.parse(signed_attrs).value),  # [0] IMPLICIT SET OF Attribute
            der.seq(der.oid(OID_ECDSA_SHA256)),
            der.octets(signature),
        )
        signed_data = der.seq(
            der.integer(3),
            der.set_of(der.seq(der.oid(ts.OID_SHA256), der.null())),
            der.seq(der.oid(ts.OID_TST_INFO), der.context(0, der.octets(tst_info))),
            der.context(0, cert_der),
            der.set_of(signer_info),
        )
        token = der.seq(der.oid(ts.OID_SIGNED_DATA), der.context(0, signed_data))
        return der.seq(der.seq(der.integer(0)), token)


def _name(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Adjudicator demo (fictional)"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )


def _make(folder: Path) -> DemoTsa:
    now = datetime.now(UTC) - timedelta(days=400)
    root_key = ec.generate_private_key(ec.SECP256R1())
    root = (
        x509.CertificateBuilder()
        .subject_name(_name(ROOT_NAME))
        .issuer_name(_name(ROOT_NAME))
        .public_key(root_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=3650 * 3))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(root_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(TSA_NAME))
        .issuer_name(root.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=3650 * 2))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]), critical=True)
        .sign(root_key, hashes.SHA256())
    )
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    key_path = folder / "tsa-key.pem"
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    key_path.chmod(0o600)
    (folder / "tsa-cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "root.pem").write_bytes(root.public_bytes(serialization.Encoding.PEM))
    return DemoTsa(root, cert, key)


def load_or_create(data_dir: Path) -> DemoTsa:
    folder = data_dir / FOLDER
    key_path = folder / "tsa-key.pem"
    if not key_path.exists():
        return _make(folder)
    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("The demo TSA key isn't an EC key.")
    return DemoTsa(
        root=x509.load_pem_x509_certificate((folder / "root.pem").read_bytes()),
        cert=x509.load_pem_x509_certificate((folder / "tsa-cert.pem").read_bytes()),
        key=key,
    )


def root_path(data_dir: Path) -> Path:
    return data_dir / FOLDER / "root.pem"
