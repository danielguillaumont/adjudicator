"""Collect Microsoft Tenant Configuration Management (TCM) state from Graph (read-only).

TCM (Microsoft Graph v1.0, ``/admin/configurationManagement``) compares a tenant with
baselines every six hours and reports configuration drifts. Microsoft keeps an active
drift while it lasts, deletes a fixed drift 30 days after it is resolved, and deletes a
monitor's results and drifts when its baseline changes. Adjudicator collects the state on
a schedule and keeps it as signed evidence, so none of that is lost
(docs/adr/0019-tcm-collector.md).

Only GET requests are made (``GraphClient`` has no other method). Monitors and baselines
are never created or changed. Every call needs ``ConfigurationMonitoring.Read.All``,
granted to Adjudicator's own app; TCM itself also needs its service principal added to
the tenant (docs/tcm.md).

The raw document (schema ``adjudicator.tcm-raw/1``) is Graph's own objects plus what
couldn't be collected and why. ``parsers.tcm`` reads it; the importer stores it as an
artifact.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final

from adjudicator.graph_client import GraphClient, GraphError

RAW_SCHEMA: Final = "adjudicator.tcm-raw/1"
COLLECTOR_VERSION: Final = "graph-tcm/1"
PERMISSION: Final = "ConfigurationMonitoring.Read.All"
BASE: Final = "/admin/configurationManagement"
MONITORS: Final = f"{BASE}/configurationMonitors"
RESULTS: Final = f"{BASE}/configurationMonitoringResults"
DRIFT_SELECT: Final = (
    "id,monitorId,tenantId,resourceType,baselineResourceDisplayName,firstReportedDateTime,"
    "status,resourceInstanceIdentifier,driftedProperties"
)
DRIFTS: Final = f"{BASE}/configurationDrifts?$select={DRIFT_SELECT}"
MAX_MONITORS: Final = 30  # Microsoft's limit per tenant


class TcmPermissionError(GraphError):
    """Adjudicator's app can't read TCM, so nothing can be collected."""


def baseline_path(monitor_id: str) -> str:
    return f"{MONITORS}/{monitor_id}/baseline"


def collect(
    client: GraphClient,
    *,
    tenant_guid: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    """One TCM collection. Raises TcmPermissionError when monitors can't be read."""
    taken_at = clock().astimezone(UTC)
    raw: dict[str, Any] = {
        "schema": RAW_SCHEMA,
        "collector": COLLECTOR_VERSION,
        "tenantId": tenant_guid,
        "takenAt": taken_at.isoformat().replace("+00:00", "Z"),
        "monitors": [],
        "monitoringResults": [],
        "drifts": [],
        "missing": [],
    }
    try:
        monitors = client.all(MONITORS)
    except GraphError as error:
        if error.status in (401, 403):
            raise TcmPermissionError(
                f"Graph refused to list TCM monitors (HTTP {error.status}). Grant {PERMISSION} "
                "to Adjudicator's app, and add the TCM service principal to the tenant "
                "(docs/tcm.md).",
                status=error.status,
                code=error.code,
                path=error.path,
            ) from None
        raise
    for monitor in monitors[:MAX_MONITORS]:
        entry = dict(monitor)
        monitor_id = str(monitor.get("id") or "")
        try:
            entry["baseline"] = client.get(baseline_path(monitor_id)) if monitor_id else None
        except GraphError as error:
            entry["baseline"] = None
            _missing(raw, f"baseline of monitor {monitor_id}", error)
        entry.pop("@odata.context", None)
        if isinstance(entry.get("baseline"), dict):
            entry["baseline"].pop("@odata.context", None)
            entry["baseline"].pop("@microsoft.graph.tips", None)
        raw["monitors"].append(entry)
    for name, path in (("monitoringResults", RESULTS), ("drifts", DRIFTS)):
        try:
            raw[name] = client.all(path)
        except GraphError as error:
            _missing(raw, name, error)
    return raw


def _missing(raw: dict[str, Any], section: str, error: GraphError) -> None:
    reason = (
        f"Graph refused access (HTTP {error.status}). Grant {PERMISSION} and run it again."
        if error.status in (401, 403)
        else f"Graph failed (HTTP {error.status}): {error}"
    )
    raw["missing"].append({"section": section, "permission": PERMISSION, "reason": reason})
