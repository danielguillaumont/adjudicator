"""Prowler JSON-OCSF parser for the Microsoft 365 provider. Pure.

Prowler (Apache-2.0) writes ``prowler m365 -M json-ocsf`` output as a JSON array of
OCSF Detection Finding records, one per check *per resource*. Fields used, as written by
``prowler/lib/outputs/ocsf/ocsf.py``:

- ``metadata.event_code``: the check ID (``entra_admin_users_mfa_enabled``)
- ``status_code``: ``PASS``, ``FAIL`` or ``MANUAL``
- ``status``: ``New``, or ``Suppressed`` when the finding is muted
- ``status_detail``: the human-readable result
- ``finding_info.title``, ``severity``, ``remediation.references``
- ``unmapped.compliance``: framework → requirement IDs (``{"CIS-6.0": ["1.1.1"]}``)
- ``cloud.provider`` (``m365``), ``cloud.account`` and ``cloud.org`` for the tenant
- ``time_dt`` or ``time``, ``metadata.product.version``

Adjudicator stores one result per check, so findings are rolled up per check
(docs/adr/0017-prowler-import.md):

====================================  ==============================================
Findings for one check                Outcome
====================================  ==============================================
any unmuted FAIL                      fail
else any unmuted MANUAL               manual
else any unmuted PASS                 pass
all muted                             skipped, ``override = omitted``, original kept
unknown status codes only             error
====================================  ==============================================

Muted findings are the owner's choice not to evaluate (like ScubaGear's ``OmitPolicy``),
so they never turn a failure into a pass.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from adjudicator.parsers.common import (
    MAX_RESULTS,
    Outcome,
    ParsedResult,
    ParsedRun,
    ParseError,
    clean_domain,
    decode_json,
    parse_timestamp,
    text_field,
)

PARSER_VERSION: Final = "prowler-ocsf-1"
CHECK_PREFIX: Final = "prowler:"
MAX_FINDINGS: Final = 200_000
MAX_DETAIL_LINES: Final = 5

# Outcome names, not secrets.
_STATUS: Final[dict[str, Outcome]] = {
    "pass": "pass",  # nosec B105
    "fail": "fail",
    "manual": "manual",
}
_RANK: Final[dict[Outcome, int]] = {
    "fail": 4,
    "manual": 3,
    "pass": 2,  # nosec B105
    "error": 1,
}
_CHECK_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,120}$")
_GUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_SEVERITY: Final = {"informational", "low", "medium", "high", "critical", "fatal", "other"}


def map_status(value: object) -> Outcome:
    if not isinstance(value, str):
        return "error"
    return _STATUS.get(value.strip().lower(), "error")


def _is_finding(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    metadata = item.get("metadata")
    return (
        isinstance(metadata, dict)
        and isinstance(metadata.get("event_code"), str)
        and "status_code" in item
        and isinstance(item.get("finding_info"), dict)
    )


def looks_like_prowler(document: object) -> bool:
    """A JSON array whose first record is a Prowler OCSF Detection Finding."""
    if not isinstance(document, list) or not document:
        return False
    first = document[0]
    if not _is_finding(first):
        return False
    product = first["metadata"].get("product")
    return isinstance(product, dict) and str(product.get("name", "")).lower() == "prowler"


def _provider(item: dict[str, Any]) -> str:
    for key in ("cloud", "unmapped"):
        part = item.get(key)
        value = part.get("provider") if isinstance(part, dict) else None
        if isinstance(value, str):
            return value.strip().lower()
    return ""


def _muted(item: dict[str, Any]) -> bool:
    status = item.get("status")
    if isinstance(status, str) and status.strip().lower() == "suppressed":
        return True
    return item.get("status_id") == 3  # OCSF StatusID.Suppressed


def _moment(item: dict[str, Any]) -> datetime | None:
    value = item.get("time_dt")
    if isinstance(value, str) and value.strip():
        try:
            return parse_timestamp(value, field_name="time_dt")
        except ParseError:
            return None
    value = item.get("time")
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        try:
            return datetime.fromtimestamp(value, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    return None


def _compliance(item: dict[str, Any]) -> dict[str, list[str]]:
    unmapped = item.get("unmapped")
    raw = unmapped.get("compliance") if isinstance(unmapped, dict) else None
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, list[str]] = {}
    for framework, ids in list(raw.items())[:100]:
        if not isinstance(framework, str) or not isinstance(ids, list):
            continue
        refs = sorted({i.strip()[:40] for i in ids if isinstance(i, str) and i.strip()})
        if refs:
            clean[framework.strip()[:60]] = refs[:200]
    return clean


@dataclass
class _Check:
    check_id: str
    title: str = ""
    severity: str | None = None
    help_url: str | None = None
    service: str = ""
    compliance: dict[str, set[str]] = field(default_factory=dict)
    counts: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(("pass", "fail", "manual", "error", "muted"), 0)
    )
    best: Outcome | None = None
    muted_best: Outcome | None = None
    details: list[str] = field(default_factory=list)

    def add(self, item: dict[str, Any]) -> None:
        outcome = map_status(item.get("status_code"))
        info = item["finding_info"]
        if not self.title:
            self.title = text_field(info.get("title"), limit=1000) or self.check_id
        severity = item.get("severity")
        if (
            self.severity is None
            and isinstance(severity, str)
            and severity.strip().lower() in _SEVERITY
        ):
            self.severity = severity.strip()[:40]
        if self.help_url is None:
            self.help_url = _reference(item)
        if not self.service:
            self.service = _service(item)
        for framework, refs in _compliance(item).items():
            self.compliance.setdefault(framework, set()).update(refs)
        if _muted(item):
            self.counts["muted"] += 1
            self.muted_best = _worse(self.muted_best, outcome)
            return
        self.counts[outcome] += 1
        self.best = _worse(self.best, outcome)
        if outcome in ("fail", "manual", "error") and len(self.details) < MAX_DETAIL_LINES:
            detail = text_field(item.get("status_detail"), limit=500)
            if detail:
                self.details.append(detail)

    def result(self) -> ParsedResult:
        total = sum(self.counts.values())
        summary = _summary(self.counts, total)
        attributes: dict[str, Any] = {
            "service": self.service,
            "resources": total,
            "counts": dict(self.counts),
            "compliance": {k: sorted(v) for k, v in sorted(self.compliance.items())},
        }
        if self.best is None:
            # Every finding for this check was muted by the owner.
            return ParsedResult(
                check_ref=f"{CHECK_PREFIX}{self.check_id}",
                title=self.title,
                help_url=self.help_url,
                outcome="skipped",
                severity=self.severity,
                details=summary,
                original_outcome=self.muted_best,
                override="omitted",
                override_note="Muted in Prowler.",
                attributes=attributes,
            )
        lines = [summary, *self.details]
        if len(self.details) == MAX_DETAIL_LINES:
            lines.append("More findings are in the stored Prowler file.")
        return ParsedResult(
            check_ref=f"{CHECK_PREFIX}{self.check_id}",
            title=self.title,
            help_url=self.help_url,
            outcome=self.best,
            severity=self.severity,
            details="\n".join(lines),
            attributes=attributes,
        )


def _worse(current: Outcome | None, new: Outcome) -> Outcome:
    if current is None:
        return new
    return new if _RANK.get(new, 0) > _RANK.get(current, 0) else current


def _summary(counts: dict[str, int], total: int) -> str:
    noun = "resource" if total == 1 else "resources"
    parts = [f"{counts[k]} {k}" for k in ("fail", "manual", "pass", "error", "muted") if counts[k]]
    return f"Prowler checked {total} {noun}: " + ", ".join(parts) + "."


def _reference(item: dict[str, Any]) -> str | None:
    remediation = item.get("remediation")
    refs: Iterable[object] = ()
    if isinstance(remediation, dict) and isinstance(remediation.get("references"), list):
        refs = remediation["references"]
    for ref in refs:
        if isinstance(ref, str) and ref.startswith("https://") and len(ref) <= 500:
            return ref
    return None


def _service(item: dict[str, Any]) -> str:
    resources = item.get("resources")
    if isinstance(resources, list) and resources and isinstance(resources[0], dict):
        group = resources[0].get("group")
        if isinstance(group, dict):
            return text_field(group.get("name"), limit=80)
    return ""


def _tenant(item: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    """(tenant GUID, tenant name, primary domain) from the cloud/account fields."""
    guid: str | None = None
    name: str | None = None
    domain: str | None = None
    candidates: list[object] = []
    cloud = item.get("cloud")
    if isinstance(cloud, dict):
        for key in ("account", "org"):
            part = cloud.get(key)
            if isinstance(part, dict):
                candidates += [part.get("uid"), part.get("name")]
    metadata = item.get("metadata")
    if isinstance(metadata, dict):
        candidates.append(metadata.get("tenant_uid"))
    unmapped = item.get("unmapped")
    if isinstance(unmapped, dict):
        candidates.append(unmapped.get("provider_uid"))
    for value in candidates:
        if not isinstance(value, str) or not value.strip():
            continue
        text = value.strip()
        if _GUID.match(text):
            guid = guid or text.lower()
        elif "." in text and " " not in text and clean_domain(text):
            domain = domain or clean_domain(text)
        else:
            name = name or text[:200]
    return guid, name, domain


def parse(data: bytes) -> ParsedRun:
    document = decode_json(data, tool_label="Prowler")
    if not looks_like_prowler(document):
        raise ParseError(
            "This file doesn't look like Prowler output: it needs a JSON array of OCSF "
            "findings. Run Prowler with -M json-ocsf and pick the .ocsf.json file."
        )
    if len(document) > MAX_FINDINGS:
        raise ParseError(f"The file has more than {MAX_FINDINGS} findings.")
    checks: dict[str, _Check] = {}
    moments: list[datetime] = []
    version = "unknown"
    tenant: tuple[str | None, str | None, str | None] = (None, None, None)
    for item in document:
        if not _is_finding(item):
            raise ParseError("A Prowler entry is not an OCSF Detection Finding.")
        provider = _provider(item)
        if provider and provider not in ("m365", "microsoft365"):
            raise ParseError(
                f"This is Prowler output for {provider[:20]}. Adjudicator imports Prowler's "
                "Microsoft 365 results: run prowler m365 -M json-ocsf."
            )
        check_id = item["metadata"]["event_code"].strip()
        if not _CHECK_ID.match(check_id):
            raise ParseError("A Prowler finding has an invalid check ID.")
        if check_id not in checks:
            if len(checks) >= MAX_RESULTS:
                raise ParseError(f"The file has more than {MAX_RESULTS} checks.")
            checks[check_id] = _Check(check_id)
        checks[check_id].add(item)
        moment = _moment(item)
        if moment is not None:
            moments.append(moment)
        if version == "unknown":
            product = item["metadata"].get("product")
            if isinstance(product, dict) and isinstance(product.get("version"), str):
                version = product["version"].strip()[:50] or "unknown"
        if tenant == (None, None, None):
            tenant = _tenant(item)
    if not moments:
        raise ParseError("No Prowler finding has a time (time_dt or time).")
    guid, name, domain = tenant
    return ParsedRun(
        tool="prowler",
        tool_version=version,
        parser_version=PARSER_VERSION,
        executed_at=max(moments),
        tenant_guid=guid,
        tenant_name=name,
        tenant_domain=domain,
        results=tuple(c.result() for c in checks.values()),
    )
