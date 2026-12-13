"""Read-only collection of Conditional Access policies (v5 M1).

``GET /identity/conditionalAccess/policies`` and ``…/namedLocations``, both with
``Policy.Read.All`` (least privileged per Microsoft's documentation, checked
2026-12-13; ADR 0035). Nothing is written to the tenant. The raw collection is
never stored as-is: ``ca_store`` resolves and redacts it first.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final

from adjudicator.graph_client import GraphClient, GraphError

RAW_SCHEMA: Final = "adjudicator.ca-raw/1"
PERMISSION: Final = "Policy.Read.All"
POLICIES: Final = "/identity/conditionalAccess/policies"
NAMED_LOCATIONS: Final = "/identity/conditionalAccess/namedLocations"
MAX_POLICIES: Final = 1000


class CaPermissionError(GraphError):
    """Graph refused to list policies; the message names the permission to grant."""


def collect(
    client: GraphClient,
    *,
    tenant_guid: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "schema": RAW_SCHEMA,
        "tenantId": tenant_guid,
        "takenAt": clock().isoformat().replace("+00:00", "Z"),
        "policies": [],
        "namedLocations": [],
        "missing": [],
    }
    try:
        policies = client.all(POLICIES)
    except GraphError as error:
        if error.status in (401, 403):
            raise CaPermissionError(
                f"Graph refused to list Conditional Access policies (HTTP {error.status}). "
                f"Grant {PERMISSION} to Adjudicator's app (docs/graph-permissions.md).",
                status=error.status,
                code=error.code,
                path=error.path,
            ) from None
        raise
    raw["policies"] = [_clean(p) for p in policies[:MAX_POLICIES]]
    try:
        raw["namedLocations"] = [_clean(n) for n in client.all(NAMED_LOCATIONS)]
    except GraphError as error:
        raw["missing"].append(
            {"section": "namedLocations", "reason": f"HTTP {error.status}: {error.code or 'error'}"}
        )
    return raw


def _clean(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if not k.startswith("@odata") and "@odata" not in k}


def fixed_clock(at: datetime) -> Callable[[], datetime]:
    return lambda: at
