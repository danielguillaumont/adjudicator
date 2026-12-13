"""Portfolio: every tenant on one screen, sorted by what needs attention.

Built from the same docket, collection, drift and access-review logic as each tenant's
own pages, so the numbers always match. No score: counts of named statuses only.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adjudicator.dockets import framework_dockets
from adjudicator.models import CollectionRun, ConfigDrift, Framework, LedgerEntry, Tenant
from adjudicator.parsers import LABELS
from adjudicator.status import STATUS_ORDER

# A source with no collection for longer than this is called quiet on the portfolio.
QUIET_DAYS: Final = 7
CORE_TOOLS: Final = ("maester", "scubagear")


@dataclass
class SourceAge:
    tool: str
    last_run_at: datetime | None
    quiet: bool


@dataclass
class TenantRow:
    tenant: Tenant
    frameworks: dict[str, dict[str, int]]
    sources: list[SourceAge]
    active_drift: int | None
    privileged_unreviewed: int | None
    access_summary: str | None
    last_writ_at: datetime | None
    attention: list[str] = field(default_factory=list)

    @property
    def failing(self) -> int:
        return sum(c.get("failing", 0) for c in self.frameworks.values())

    @property
    def conflicting(self) -> int:
        return sum(c.get("conflicting", 0) for c in self.frameworks.values())

    def sort_key(self) -> tuple[Any, ...]:
        return (
            -len(self.attention),
            -self.failing,
            -self.conflicting,
            -sum(1 for s in self.sources if s.quiet),
            -(self.active_drift or 0),
            -(self.privileged_unreviewed or 0),
            self.tenant.display_name.lower(),
        )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def attention_lines(row: TenantRow) -> list[str]:
    """Plain reasons this tenant needs a look, worst first. Pure."""
    lines: list[str] = []
    if row.failing:
        lines.append(f"{_plural(row.failing, 'failing control')} across frameworks")
    if row.conflicting:
        lines.append(f"{_plural(row.conflicting, 'conflicting control')}: sources disagree")
    if row.active_drift:
        lines.append(f"{_plural(row.active_drift, 'active configuration drift')}")
    if row.privileged_unreviewed:
        lines.append(f"{_plural(row.privileged_unreviewed, 'unreviewed privileged grant')}")
    # A source never used isn't a reason: its controls show No evidence on the dockets.
    lines.extend(
        f"No {LABELS.get(source.tool, source.tool)} collection in over {QUIET_DAYS} days"  # type: ignore[call-overload]
        for source in row.sources
        if source.quiet
    )
    return lines


def tenant_row(
    session: Session, tenant: Tenant, frameworks: list[Framework], now: datetime
) -> TenantRow:
    from adjudicator.campaigns import coverage

    postures: dict[str, dict[str, int]] = {}
    for framework in frameworks:
        dockets = framework_dockets(session, tenant, framework, now)
        counts: Counter[str] = Counter(dict.fromkeys(STATUS_ORDER, 0))
        counts.update(d.status.status for d in dockets)
        counts["stale"] = sum(1 for d in dockets if d.status.stale)
        postures[framework.key] = dict(counts)

    last_runs = dict(
        session.execute(
            select(CollectionRun.tool, func.max(CollectionRun.executed_at))
            .where(CollectionRun.tenant_id == tenant.id, CollectionRun.executed_at <= now)
            .group_by(CollectionRun.tool)
        ).all()
    )
    quiet_before = now - timedelta(days=QUIET_DAYS)
    tools = [*CORE_TOOLS, *sorted(t for t in last_runs if t not in CORE_TOOLS)]
    sources = []
    for tool in tools:
        last = last_runs.get(tool)
        at = _aware(last) if last is not None else None
        sources.append(SourceAge(tool, at, at is not None and at < quiet_before))

    active_drift: int | None = None
    if "tcm" in last_runs:
        active_drift = (
            session.scalar(
                select(func.count())
                .select_from(ConfigDrift)
                .where(ConfigDrift.tenant_id == tenant.id, ConfigDrift.status == "active")
            )
            or 0
        )

    cov = coverage(session, tenant, now)
    privileged: int | None = None
    summary: str | None = None
    if cov["snapshot"] is not None:
        privileged = (cov["counts"] or {}).get("privilegedUnreviewed", 0)
        summary = cov["summary"]

    last_writ = session.scalar(
        select(func.max(LedgerEntry.created_at)).where(
            LedgerEntry.tenant_id == tenant.id, LedgerEntry.entry_type == "writ.exported"
        )
    )
    row = TenantRow(
        tenant=tenant,
        frameworks=postures,
        sources=sources,
        active_drift=active_drift,
        privileged_unreviewed=privileged,
        access_summary=summary,
        last_writ_at=_aware(last_writ) if last_writ is not None else None,
    )
    row.attention = attention_lines(row)
    return row


def build_portfolio(session: Session, now: datetime) -> list[TenantRow]:
    now = _aware(now)
    frameworks = list(session.scalars(select(Framework).order_by(Framework.name)))
    tenants = list(session.scalars(select(Tenant).order_by(Tenant.display_name)))
    rows = [tenant_row(session, tenant, frameworks, now) for tenant in tenants]
    return sorted(rows, key=TenantRow.sort_key)
