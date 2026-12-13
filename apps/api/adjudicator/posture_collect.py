"""Read-only collection of the authentication methods policy and Secure Score (v5 M2).

Two separate commands, one least-privileged read permission each (Microsoft's
documentation, checked 2026-12-13; ADR 0036). Nothing is written to the tenant.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final

from adjudicator.graph_client import GraphClient, GraphError

AUTH_METHODS_SCHEMA: Final = "adjudicator.auth-methods-raw/1"
AUTH_METHODS_PERMISSION: Final = "Policy.Read.AuthenticationMethod"
AUTH_METHODS_PATH: Final = "/policies/authenticationMethodsPolicy"
SECURE_SCORE_SCHEMA: Final = "adjudicator.securescore-raw/1"
SECURE_SCORE_PERMISSION: Final = "SecurityEvents.Read.All"
# Microsoft keeps 90 days, one object per day; ask for all of them.
SECURE_SCORE_PATH: Final = "/security/secureScores?$top=90"


class PosturePermissionError(GraphError):
    """Graph refused; the message names the permission to grant."""


def _now(clock: Callable[[], datetime] | None) -> str:
    return (clock or (lambda: datetime.now(UTC)))().isoformat().replace("+00:00", "Z")


def _refused(error: GraphError, what: str, permission: str) -> PosturePermissionError:
    return PosturePermissionError(
        f"Graph refused to read {what} (HTTP {error.status}). Grant {permission} to "
        "Adjudicator's app (docs/graph-permissions.md).",
        status=error.status,
        code=error.code,
        path=error.path,
    )


def collect_auth_methods(
    client: GraphClient, *, tenant_guid: str, clock: Callable[[], datetime] | None = None
) -> dict[str, Any]:
    try:
        policy = client.get(AUTH_METHODS_PATH)
    except GraphError as error:
        if error.status in (401, 403):
            raise _refused(
                error, "the authentication methods policy", AUTH_METHODS_PERMISSION
            ) from None
        raise
    policy = {k: v for k, v in policy.items() if "@odata" not in k}
    return {
        "schema": AUTH_METHODS_SCHEMA,
        "tenantId": tenant_guid,
        "takenAt": _now(clock),
        "policy": policy,
    }


def collect_secure_scores(
    client: GraphClient, *, tenant_guid: str, clock: Callable[[], datetime] | None = None
) -> dict[str, Any]:
    try:
        scores = client.all(SECURE_SCORE_PATH)
    except GraphError as error:
        if error.status in (401, 403):
            raise _refused(error, "Secure Score", SECURE_SCORE_PERMISSION) from None
        raise
    return {
        "schema": SECURE_SCORE_SCHEMA,
        "tenantId": tenant_guid,
        "takenAt": _now(clock),
        "scores": scores,
    }
