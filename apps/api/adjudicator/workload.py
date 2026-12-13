"""Workload identities: an explained risk level for every service principal (v4 M1).

Pure: works on plain values, so it's unit-testable and runs the same for the API,
the CLI and writs. Levels are named (Critical, High, Medium, Low, None), each with
the findings that set it. There is no score.

Which Microsoft Graph application permissions count as tier-0 equivalent (sources in
ADR 0029, checked 2026-12-13):

- ``RoleManagement.ReadWrite.Directory``: can assign any directory role, including
  Global Administrator.
- ``AppRoleAssignment.ReadWrite.All``: can grant itself any app permission, including
  the one above, without admin consent.
- ``Application.ReadWrite.All``: can add a credential to any app, including one that
  holds a tier-0 permission, and act as it.
- ``Policy.ReadWrite.PermissionGrant``: can create a permission grant policy that lets
  an app be granted ``RoleManagement.ReadWrite.Directory``.

``Directory.ReadWrite.All`` and the rest of the high-impact list are **high**, not
tier 0. Sign-in activity for service principals isn't collected, so whether an app is
used is reported as unknown, never as "unused".
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal

from adjudicator.identity import HIGH_PRIVILEGE_GRAPH_PERMISSIONS

Level = Literal["critical", "high", "medium", "low", "none"]
LEVELS: Final[tuple[Level, ...]] = ("critical", "high", "medium", "low", "none")
LEVEL_LABELS: Final[dict[str, str]] = {
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "none": "None",
}
TIER0_APP_PERMISSIONS: Final = frozenset(
    {
        "RoleManagement.ReadWrite.Directory",
        "AppRoleAssignment.ReadWrite.All",
        "Application.ReadWrite.All",
        "Policy.ReadWrite.PermissionGrant",
    }
)
HIGH_APP_PERMISSIONS: Final = frozenset(HIGH_PRIVILEGE_GRAPH_PERMISSIONS - TIER0_APP_PERMISSIONS)
LONG_LIVED: Final = timedelta(days=730)
EXPIRY_WARNING: Final = timedelta(days=30)
USAGE_UNKNOWN: Final = "Whether it's used is unknown: service principal sign-ins aren't collected."


@dataclass(frozen=True)
class Credential:
    kind: Literal["secret", "certificate"]
    start: datetime | None
    end: datetime | None


@dataclass(frozen=True)
class WorkloadInput:
    key: str
    label: str
    registered_here: bool
    home_tenant: bool | None  # None: not recorded (older snapshots)
    enabled: bool | None
    owners: int
    credentials: Sequence[Credential] = ()
    graph_app_permissions: Sequence[str] = ()
    other_app_permissions: Sequence[str] = ()
    delegated_all_users: Sequence[str] = ()  # Graph scopes consented for all users


@dataclass(frozen=True)
class Finding:
    code: str
    level: Level
    message: str


@dataclass(frozen=True)
class Assessment:
    key: str
    label: str
    level: Level
    tier: Literal["tier0", "high", "standard", "none"]
    findings: list[Finding] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)

    @property
    def label_level(self) -> str:
        return LEVEL_LABELS[self.level]


def _worst(levels: Iterable[Level]) -> Level:
    found = list(levels)
    return next((level for level in LEVELS if level in found), "none")


def _days(delta: timedelta) -> int:
    return int(delta.total_seconds() // 86400)


def assess(item: WorkloadInput, at: datetime) -> Assessment:
    """Findings and a named level for one service principal, as of ``at``."""
    findings: list[Finding] = []
    graph = sorted(set(item.graph_app_permissions))
    tier0 = [p for p in graph if p in TIER0_APP_PERMISSIONS]
    high = [p for p in graph if p in HIGH_APP_PERMISSIONS]
    delegated_high = sorted(
        {s for s in item.delegated_all_users if s in HIGH_PRIVILEGE_GRAPH_PERMISSIONS}
    )
    for permission in tier0:
        findings.append(
            Finding(
                "tier0-permission",
                "critical",
                f"Holds {permission}: as good as Global Administrator.",
            )
        )
    if high:
        findings.append(
            Finding(
                "high-permission",
                "high",
                f"Holds high-impact Graph permissions: {', '.join(high)}.",
            )
        )
    if delegated_high:
        findings.append(
            Finding(
                "high-delegated",
                "high",
                f"Consented for all users to act with: {', '.join(delegated_high)}.",
            )
        )
    powerful = bool(tier0 or high or delegated_high)
    if item.home_tenant is False and powerful:
        findings.append(
            Finding(
                "foreign-powerful",
                "medium",
                "Registered in another organisation's tenant, which controls its credentials.",
            )
        )
    if item.registered_here and item.owners == 0 and (graph or item.other_app_permissions):
        findings.append(
            Finding(
                "no-owner",
                "high" if powerful else "medium",
                "Has application permissions but no owner to answer for it.",
            )
        )

    valid = [c for c in item.credentials if c.end is None or c.end > at]
    expired = [c for c in item.credentials if c.end is not None and c.end <= at]
    secrets = [c for c in valid if c.kind == "secret"]
    if secrets:
        findings.append(
            Finding(
                "secret",
                "medium" if powerful else "low",
                "Authenticates with a client secret; a certificate or federated credential "
                "can't be copied as easily.",
            )
        )
    for credential in valid:
        if credential.start and credential.end and credential.end - credential.start > LONG_LIVED:
            findings.append(
                Finding(
                    "long-lived",
                    "medium",
                    f"A {credential.kind} is valid for {_days(credential.end - credential.start)} "
                    "days in total (more than two years).",
                )
            )
            break
    soon = [c for c in valid if c.end is not None and c.end - at <= EXPIRY_WARNING]
    if soon:
        days = min(_days(c.end - at) for c in soon if c.end)
        findings.append(Finding("expiring", "low", f"A credential expires in {days} days."))
    if expired and not valid and item.registered_here:
        findings.append(
            Finding(
                "only-expired",
                "medium" if powerful else "low",
                "Only expired credentials: it can't sign in with them, but keeps its permissions.",
            )
        )
    if item.enabled is False:
        findings.append(Finding("disabled", "none", "Sign-in is disabled."))
    level = _worst(f.level for f in findings)
    tier: Literal["tier0", "high", "standard", "none"] = (
        "tier0"
        if tier0
        else "high"
        if powerful
        else "standard"
        if graph or item.other_app_permissions or item.delegated_all_users
        else "none"
    )
    order = {lvl: i for i, lvl in enumerate(LEVELS)}
    findings.sort(key=lambda f: order[f.level])
    return Assessment(
        key=item.key,
        label=item.label,
        level=level,
        tier=tier,
        findings=findings,
        permissions=[*graph, *sorted(set(item.other_app_permissions))],
    )


def assess_all(items: Iterable[WorkloadInput], at: datetime) -> list[Assessment]:
    """Every assessment, the riskiest first."""
    order = {lvl: i for i, lvl in enumerate(LEVELS)}
    out = [assess(item, at) for item in items]
    out.sort(key=lambda a: (order[a.level], -len(a.findings), a.label.lower()))
    return out
