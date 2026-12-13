"""Microsoft TCM collection parser (``adjudicator.tcm-raw/1``). Pure.

One collection becomes one run with one check per **resource type** a monitor covers
(``tcm:microsoft.entra.conditionalaccesspolicy``), docs/adr/0019-tcm-collector.md:

==============================================================  ===================
Resource type                                                   Outcome
==============================================================  ===================
an active drift reported for it (by an active monitor)          fail
in an active monitor's baseline, latest monitor run failed      error
in an active monitor's baseline, no active drift                pass
only in inactive monitors' baselines                            skipped
==============================================================  ===================

The details name each drifted resource and property with its current and desired values,
so the docket shows exactly what moved. Values are redacted on import like any detail.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from adjudicator.parsers.common import (
    MAX_RESULTS,
    Outcome,
    ParsedResult,
    ParsedRun,
    ParseError,
    decode_json,
    parse_timestamp,
    text_field,
)

PARSER_VERSION: Final = "tcm-1"
CHECK_PREFIX: Final = "tcm:"
RAW_SCHEMA: Final = "adjudicator.tcm-raw/1"
MAX_DRIFT_LINES: Final = 10
_TYPE = re.compile(r"^[a-z0-9][a-z0-9._\-]{0,100}$")
_GUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def looks_like_tcm(document: object) -> bool:
    return isinstance(document, dict) and document.get("schema") == RAW_SCHEMA


def resource_type(value: object) -> str | None:
    """A lower-case TCM resource type, or None when ``value`` isn't one."""
    if not isinstance(value, str):
        return None
    candidate = value.strip().lower()
    if not _TYPE.match(candidate):
        return None
    # The older microsoft.aad.* spelling names the same Entra resources.
    if candidate.startswith("microsoft.aad."):
        candidate = "microsoft.entra." + candidate.removeprefix("microsoft.aad.")
    return candidate


def _text(value: object, limit: int = 300) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list):
        return ", ".join(_text(v, 80) for v in value[:10])[:limit]
    return text_field(value, limit=limit)


def drift_line(drift: dict[str, Any]) -> str:
    """ "Block untrusted locations (Conditional Access): State is Disabled, expected Enabled."""
    name = _text(drift.get("baselineResourceDisplayName"), 200) or "A resource"
    instance = drift.get("resourceInstanceIdentifier")
    if isinstance(instance, dict) and instance:
        parts = [
            f"{_text(k, 60)} {_text(v, 120)}"
            for k, v in list(instance.items())[:3]
            if _text(v, 120) and _text(v, 120) != name
        ]
        if parts:
            name = f"{name} ({', '.join(parts)})"
    changes = []
    for prop in (drift.get("driftedProperties") or [])[:10]:
        if not isinstance(prop, dict):
            continue
        prop_name = _text(prop.get("propertyName"), 80) or "a property"
        current = _text(prop.get("currentValue"), 120) or "(empty)"
        if "desiredValue" in prop:
            desired = _text(prop.get("desiredValue"), 120) or "(empty)"
            changes.append(f"{prop_name} is {current}, expected {desired}")
        else:
            changes.append(f"{prop_name} is {current}")
    return f"{name}: " + ("; ".join(changes) if changes else "drifted") + "."


@dataclass
class _Type:
    resource_type: str
    names: set[str] = field(default_factory=set)
    active_monitors: set[str] = field(default_factory=set)
    inactive_monitors: set[str] = field(default_factory=set)
    drifts: list[dict[str, Any]] = field(default_factory=list)


def parse(data: bytes) -> ParsedRun:
    document = decode_json(data, tool_label="TCM")
    if not looks_like_tcm(document):
        raise ParseError(
            "This file isn't a TCM collection: it needs schema adjudicator.tcm-raw/1. "
            "Collect it with `adj collect tcm`."
        )
    tenant = document.get("tenantId")
    if not isinstance(tenant, str) or not _GUID.match(tenant):
        raise ParseError("The TCM collection has no valid tenantId.")
    taken_at = parse_timestamp(document.get("takenAt"), field_name="takenAt")
    monitors = document.get("monitors")
    drifts = document.get("drifts")
    results = document.get("monitoringResults")
    if not isinstance(monitors, list) or not isinstance(drifts, list):
        raise ParseError("The TCM collection needs monitors and drifts lists.")

    types: dict[str, _Type] = {}
    status_of: dict[str, str] = {}
    for monitor in monitors:
        if not isinstance(monitor, dict):
            raise ParseError("A TCM monitor entry is not an object.")
        monitor_id = str(monitor.get("id") or "")
        active = str(monitor.get("status") or "active").lower() == "active"
        status_of[monitor_id] = "active" if active else "inactive"
        baseline = monitor.get("baseline")
        resources = baseline.get("resources") if isinstance(baseline, dict) else None
        for resource in resources if isinstance(resources, list) else []:
            if not isinstance(resource, dict):
                continue
            kind = resource_type(resource.get("resourceType"))
            if kind is None:
                continue
            entry = types.setdefault(kind, _Type(kind))
            entry.names.add(_text(resource.get("displayName"), 200))
            (entry.active_monitors if active else entry.inactive_monitors).add(monitor_id)

    for drift in drifts:
        if not isinstance(drift, dict):
            raise ParseError("A TCM drift entry is not an object.")
        if str(drift.get("status") or "").lower() != "active":
            continue
        if status_of.get(str(drift.get("monitorId") or ""), "active") != "active":
            continue
        kind = resource_type(drift.get("resourceType"))
        if kind is None:
            continue
        types.setdefault(kind, _Type(kind)).drifts.append(drift)

    latest_run = _latest_runs(results if isinstance(results, list) else [])
    if len(types) > MAX_RESULTS:
        raise ParseError(f"The collection covers more than {MAX_RESULTS} resource types.")
    parsed = [_result(t, latest_run) for t in sorted(types.values(), key=lambda t: t.resource_type)]
    if not parsed and not monitors:
        raise ParseError(
            "The TCM collection has no monitors, so there is nothing to record. Create a "
            "monitor in Microsoft Entra Tenant Governance first (docs/tcm.md)."
        )
    return ParsedRun(
        tool="tcm",
        tool_version=text_field(document.get("collector"), limit=50) or "unknown",
        parser_version=PARSER_VERSION,
        executed_at=taken_at,
        tenant_guid=tenant.lower(),
        tenant_name=None,
        tenant_domain=None,
        results=tuple(parsed),
    )


def _latest_runs(results: list[object]) -> dict[str, tuple[datetime, str]]:
    """Each monitor's latest monitoring run: (when it started, runStatus)."""
    latest: dict[str, tuple[datetime, str]] = {}
    for item in results:
        if not isinstance(item, dict):
            continue
        try:
            started = parse_timestamp(item.get("runInitiationDateTime"), field_name="run")
        except ParseError:
            continue
        monitor_id = str(item.get("monitorId") or "")
        status = str(item.get("runStatus") or "").lower()
        if monitor_id not in latest or started > latest[monitor_id][0]:
            latest[monitor_id] = (started, status)
    return latest


def _result(entry: _Type, latest_run: dict[str, tuple[datetime, str]]) -> ParsedResult:
    names = sorted(n for n in entry.names if n)
    title = f"No drift in {entry.resource_type}"
    attributes: dict[str, Any] = {
        "resourceType": entry.resource_type,
        "baselineResources": names[:50],
        "activeMonitors": sorted(entry.active_monitors),
        "activeDrifts": len(entry.drifts),
        "driftIds": sorted(str(d.get("id") or "") for d in entry.drifts)[:200],
    }
    outcome: Outcome
    if entry.drifts:
        outcome = "fail"
        count = len(entry.drifts)
        lines = [f"{count} active drift{'s' if count != 1 else ''} reported by Microsoft TCM:"]
        lines += [drift_line(d) for d in entry.drifts[:MAX_DRIFT_LINES]]
        if count > MAX_DRIFT_LINES:
            lines.append("More drifts are in the stored TCM collection.")
        details = "\n".join(lines)
    elif entry.active_monitors:
        failed = sorted(
            m for m in entry.active_monitors if latest_run.get(m, (None, ""))[1] == "failed"
        )
        if failed:
            outcome = "error"
            details = (
                "The latest TCM monitoring run failed for this resource type's monitor, so "
                "drift can't be ruled out."
            )
        else:
            outcome = "pass"
            details = (
                f"In the baseline ({', '.join(names[:5]) or entry.resource_type}); no active drift."
            )
    else:
        outcome = "skipped"
        details = "Only inactive TCM monitors cover this resource type."
    return ParsedResult(
        check_ref=f"{CHECK_PREFIX}{entry.resource_type}",
        title=title,
        help_url="https://learn.microsoft.com/graph/api/resources/configurationdrift",
        outcome=outcome,
        severity=None,
        details=details,
        attributes=attributes,
    )


def group_drifts(document: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Every drift in a collection (any status), by monitor ID."""
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for drift in document.get("drifts") or []:
        if isinstance(drift, dict):
            out[str(drift.get("monitorId") or "")].append(drift)
    return out
