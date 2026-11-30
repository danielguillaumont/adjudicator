"""Sign-in: certificate and device code only, with a fake MSAL (no network).

The certificate is generated inside the test and never written to the repo.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from adjudicator import graph_auth
from adjudicator.graph_auth import (
    APP_SCOPES,
    DELEGATED_SCOPES,
    SignInProblem,
    certificate_token_provider,
    device_code_token_provider,
    load_certificate,
)

TENANT = "00000000-0000-4000-8000-00000000f1c7"  # fictional


def write_pem(path: Path, *, with_key: bool = True, with_cert: bool = True) -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "adjudicator-test (fictional)")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    parts = []
    if with_key:
        parts.append(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    if with_cert:
        parts.append(cert.public_bytes(serialization.Encoding.PEM))
    path.write_bytes(b"".join(parts))
    return cert.fingerprint(hashes.SHA1()).hex()


class FakeMsal:
    """Records how MSAL is used; hands out a fixed token."""

    def __init__(self, result: dict[str, Any] | None = None) -> None:
        self.result = result if result is not None else {"access_token": "fake-token"}
        self.calls: list[tuple[str, Any]] = []
        fake = self

        class TokenCache:
            pass

        class ConfidentialClientApplication:
            def __init__(self, client_id: str, **kwargs: Any) -> None:
                fake.calls.append(("confidential", {"client_id": client_id, **kwargs}))

            def acquire_token_for_client(self, scopes: list[str]) -> dict[str, Any]:
                fake.calls.append(("for_client", scopes))
                return fake.result

        class PublicClientApplication:
            def __init__(self, client_id: str, **kwargs: Any) -> None:
                fake.calls.append(("public", {"client_id": client_id, **kwargs}))

            def initiate_device_flow(self, scopes: list[str]) -> dict[str, Any]:
                fake.calls.append(("device_flow", scopes))
                return {"user_code": "ABCD", "message": "Go to the sign-in page and enter ABCD."}

            def acquire_token_by_device_flow(self, flow: dict[str, Any]) -> dict[str, Any]:
                return fake.result

            def get_accounts(self) -> list[dict[str, str]]:
                return [{"username": "owner"}]

            def acquire_token_silent(self, scopes: list[str], account: Any) -> dict[str, Any]:
                return {"access_token": "silent-token"}

        self.TokenCache = TokenCache
        self.ConfidentialClientApplication = ConfidentialClientApplication
        self.PublicClientApplication = PublicClientApplication


def test_certificate_sign_in(tmp_path: Path) -> None:
    pem = tmp_path / "reader.pem"
    thumbprint = write_pem(pem)
    assert load_certificate(pem)[1] == thumbprint
    msal = FakeMsal()
    provider = certificate_token_provider(
        tenant=TENANT, client_id="app-id", certificate=pem, msal_module=msal
    )
    assert provider() == "fake-token"
    kind, kwargs = msal.calls[0]
    assert kind == "confidential"
    assert kwargs["authority"] == f"https://login.microsoftonline.com/{TENANT}"
    credential = kwargs["client_credential"]
    assert set(credential) == {"private_key", "thumbprint"}  # never a secret
    assert credential["thumbprint"] == thumbprint
    assert msal.calls[1] == ("for_client", list(APP_SCOPES))


def test_device_code_sign_in_shows_the_code() -> None:
    shown: list[str] = []
    msal = FakeMsal()
    provider = device_code_token_provider(
        tenant=TENANT, client_id="app-id", show=shown.append, msal_module=msal
    )
    assert shown == ["Go to the sign-in page and enter ABCD."]
    assert ("device_flow", list(DELEGATED_SCOPES)) in msal.calls
    assert all("ReadWrite" not in scope for scope in DELEGATED_SCOPES)
    assert provider() == "silent-token"


@pytest.mark.parametrize(
    ("with_key", "with_cert", "message"),
    [(False, True, "no unencrypted private key"), (True, False, "no certificate")],
)
def test_bad_certificates_are_explained(
    tmp_path: Path, with_key: bool, with_cert: bool, message: str
) -> None:
    pem = tmp_path / "bad.pem"
    write_pem(pem, with_key=with_key, with_cert=with_cert)
    with pytest.raises(SignInProblem, match=message):
        load_certificate(pem)
    with pytest.raises(SignInProblem, match="Can't read"):
        load_certificate(tmp_path / "missing.pem")


def test_failed_sign_in_says_why_without_a_token(tmp_path: Path) -> None:
    pem = tmp_path / "reader.pem"
    write_pem(pem)
    msal = FakeMsal(
        {"error": "invalid_client", "error_description": "AADSTS700027: certificate not registered"}
    )
    provider = certificate_token_provider(
        tenant=TENANT, client_id="app-id", certificate=pem, msal_module=msal
    )
    with pytest.raises(SignInProblem, match="invalid_client") as raised:
        provider()
    assert "AADSTS700027" in str(raised.value)


def test_tenant_and_client_are_required(tmp_path: Path) -> None:
    with pytest.raises(SignInProblem, match="tenant ID and an app"):
        certificate_token_provider(
            tenant="", client_id="x", certificate=tmp_path / "x.pem", msal_module=FakeMsal()
        )
    with pytest.raises(SignInProblem, match="tenant ID and an app"):
        device_code_token_provider(tenant=TENANT, client_id="", msal_module=FakeMsal())


def test_no_secret_based_sign_in_exists() -> None:
    names = [
        name for name in dir(graph_auth) if "secret" in name.lower() or "password" in name.lower()
    ]
    assert names == []
