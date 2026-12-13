"""The disagreement report: every witness group whose sources disagree, per tenant.

Useful for finding scanner bugs, licence gaps and settings that only one tool reads
correctly. Uses the same rule as the Conflicting status (``status.find_disagreement``)
with the default freshness window, at one moment, for every tenant.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import witnesses
from adjudicator.config import get_settings
from adjudicator.dockets import LatestResult, latest_results
from adjudicator.models import Control, Tenant
from adjudicator.status import TOOL_NAMES, Disagreement, check_tool, find_disagreement

DEFAULT_FRESHNESS_DAYS: Final = 7
CSV_COLUMNS: Final = (
    "tenant",
    "witness_group",
    "setting",
    "side",
    "tool",
    "check",
    "outcome",
    "executed_at",
    "run_id",
)


@dataclass(frozen=True)
class TenantDisagreement:
    tenant: Tenant
    disagreement: Disagreement
    latest: dict[str, LatestResult]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def default_freshness(session: Session) -> int:
    """The freshness window most controls use (7 days unless changed in catalogs)."""
    value = session.scalar(select(Control.freshness_days).limit(1))
    return int(value) if value else DEFAULT_FRESHNESS_DAYS


def disagreements(
    session: Session, tenants: list[Tenant], at: datetime, freshness_days: int
) -> list[TenantDisagreement]:
    catalog = witnesses.load(get_settings().catalog_dir)
    refs = {ref for group in catalog.groups for ref in group.checks}
    found: list[TenantDisagreement] = []
    for tenant in tenants:
        latest = latest_results(session, tenant.id, refs, _aware(at))
        evidence = {ref: item.evidence() for ref, item in latest.items()}
        for group in catalog.groups:
            d = find_disagreement(group, evidence, at=_aware(at), freshness_days=freshness_days)
            if d is not None:
                found.append(TenantDisagreement(tenant, d, latest))
    return found


def to_csv(rows: list[TenantDisagreement]) -> str:
    """One line per check on each side, so a spreadsheet can filter by tool."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        d = row.disagreement
        for side, items in (("failed", d.failing), ("passed", d.passing)):
            for e in items:
                found = row.latest.get(e.check_ref)
                writer.writerow(
                    [
                        _safe(row.tenant.display_name),
                        d.group.key,
                        _safe(d.group.title),
                        side,
                        TOOL_NAMES.get(check_tool(e.check_ref), check_tool(e.check_ref)),
                        e.check_ref,
                        e.outcome or "",
                        _aware(e.executed_at).isoformat() if e.executed_at else "",
                        str(found.run.id) if found else "",
                    ]
                )
    return out.getvalue()


def _safe(text: str) -> str:
    """Neutralise spreadsheet formulas in free text (CSV injection)."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
