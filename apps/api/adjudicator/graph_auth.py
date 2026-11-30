"""Sign-in for Microsoft Graph: certificate (app) or device code (owner). Never secrets.

- **Certificate:** an app registration with read-only application permissions
  and a certificate credential. The PEM file holds the private key and the
  certificate; it stays where the owner put it and is read only to sign in.
- **Device code:** the owner signs in with their own account in a browser,
  for interactive use. Graph then acts with the owner's delegated permissions.

Client secrets and passwords are deliberately unsupported. Tokens live in
memory for one collection, in MSAL's in-memory cache, and are never written to
disk, logged, stored in the database or exported.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.types import PrivateKeyTypes

AUTHORITY: Final = "https://login.microsoftonline.com/{tenant}"
APP_SCOPES: Final = ("https://graph.microsoft.com/.default",)
# Delegated scopes for device-code sign-in: the same read-only set.
DELEGATED_SCOPES: Final = (
    "https://graph.microsoft.com/User.Read.All",
    "https://graph.microsoft.com/AuditLog.Read.All",
    "https://graph.microsoft.com/RoleManagement.Read.Directory",
    "https://graph.microsoft.com/GroupMember.Read.All",
    "https://graph.microsoft.com/Application.Read.All",
    "https://graph.microsoft.com/LicenseAssignment.Read.All",
    "https://graph.microsoft.com/Directory.Read.All",
)


class SignInProblem(RuntimeError):
    """Sign-in failed; the message says what to fix. It never contains a token."""


def load_certificate(path: Path) -> tuple[str, str]:
    """Read a PEM with a private key and a certificate: (private key PEM, SHA-1 thumbprint)."""
    try:
        data = path.read_bytes()
    except OSError:
        raise SignInProblem(f"Can't read the certificate file {path}.") from None
    try:
        key: PrivateKeyTypes = serialization.load_pem_private_key(data, password=None)
    except (ValueError, TypeError):
        raise SignInProblem(
            f"{path.name} has no unencrypted private key. Export the certificate as a PEM "
            "with its private key (see docs/graph-permissions.md)."
        ) from None
    try:
        certificate = x509.load_pem_x509_certificate(data)
    except ValueError:
        raise SignInProblem(f"{path.name} has no certificate next to the private key.") from None
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    # MSAL identifies the certificate by its SHA-1 thumbprint, as Entra shows it.
    # It is an identifier, not a security control.
    thumbprint = certificate.fingerprint(hashes.SHA1()).hex()  # noqa: S303  # nosec B303
    return pem, thumbprint


def _token(result: dict[str, Any] | None) -> str:
    if result and isinstance(result.get("access_token"), str):
        return str(result["access_token"])
    error = (result or {}).get("error") or "unknown_error"
    description = str((result or {}).get("error_description") or "").split("\r\n")[0][:300]
    raise SignInProblem(f"Sign-in failed ({error}). {description}".strip())


def certificate_token_provider(
    *, tenant: str, client_id: str, certificate: Path, msal_module: Any = None
) -> Callable[[], str]:
    """A token provider for an app registration with a certificate credential."""
    if not tenant or not client_id:
        raise SignInProblem(
            "A tenant ID and an app (client) ID are needed for certificate sign-in."
        )
    msal = msal_module or _msal()
    private_key, thumbprint = load_certificate(certificate)
    app = msal.ConfidentialClientApplication(
        client_id,
        authority=AUTHORITY.format(tenant=tenant),
        client_credential={"private_key": private_key, "thumbprint": thumbprint},
        token_cache=msal.TokenCache(),
    )

    def provider() -> str:
        return _token(app.acquire_token_for_client(scopes=list(APP_SCOPES)))

    return provider


def device_code_token_provider(
    *,
    tenant: str,
    client_id: str,
    show: Callable[[str], None] = print,
    scopes: Sequence[str] = DELEGATED_SCOPES,
    msal_module: Any = None,
) -> Callable[[], str]:
    """A token provider that signs the owner in with a device code, once."""
    if not tenant or not client_id:
        raise SignInProblem(
            "A tenant ID and an app (client) ID are needed for device-code sign-in."
        )
    msal = msal_module or _msal()
    app = msal.PublicClientApplication(
        client_id, authority=AUTHORITY.format(tenant=tenant), token_cache=msal.TokenCache()
    )
    flow = app.initiate_device_flow(scopes=list(scopes))
    if "user_code" not in flow:
        raise SignInProblem(f"Device-code sign-in couldn't start ({flow.get('error', 'unknown')}).")
    show(str(flow["message"]))
    token = _token(app.acquire_token_by_device_flow(flow))
    accounts = app.get_accounts()

    def provider() -> str:
        if accounts:
            silent = app.acquire_token_silent(list(scopes), account=accounts[0])
            if silent and silent.get("access_token"):
                return str(silent["access_token"])
        return token

    return provider


def _msal() -> Any:
    import msal

    return msal
