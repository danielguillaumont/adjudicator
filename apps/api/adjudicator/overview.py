"""Tenant posture at a glance: status counts, latest runs, drift, stale rulings and
exceptions that need attention. Counts and named states only, never a score."""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.dockets import ControlDocket, exception_state, framework_dockets
from adjudicator.drift import DayCoverage, DriftEvent, RunOutcomes, day_coverage, drift_events
from adjudicator.models import (
    Check,
    CheckResult,
    CollectionRun,
    Control,
    ControlException,
    Framework,
    Tenant,
)
from adjudicator.status import STATUS_ORDER

WINDOW_DAYS: Final = 30
DRIFT_LIMIT: Final = 12
EXPIRY_HORIZON_DAYS: Final = 30
TOOLS: Final = ("maester", "scubagear")
# Optional sources: shown only for tenants that have runs from them.
OPTIONAL_TOOLS: Final = ("prowler", "tcm", "checks")


@dataclass
class FrameworkPosture:
    framework: Framework
    counts: dict[str, int]


@dataclass
class ToolPosture:
    tool: str
    latest: CollectionRun | None
    outcome_counts: dict[str, int]
    coverage: DayCoverage


@dataclass
class StaleRuling:
    framework: Framework
    docket: ControlDocket


@dataclass
class ExceptionAttention:
    exception: ControlException
    control: Control
    framework: Framework
    state: str


@dataclass
class Overview:
    tenant: Tenant
    at: datetime
    frameworks: list[FrameworkPosture]
    tools: list[ToolPosture]
    drift: list[DriftEvent]
    check_titles: dict[str, str]
    stale_rulings: list[StaleRuling]
    exceptions: list[ExceptionAttention] = field(default_factory=list)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def runs_with_outcomes(session: Session, runs: list[CollectionRun]) -> list[RunOutcomes]:
    if not runs:
        return []
    outcomes: dict[uuid.UUID, dict[str, str]] = {run.id: {} for run in runs}
    for run_id, ref, outcome in session.execute(
        select(CheckResult.run_id, CheckResult.check_ref, CheckResult.outcome).where(
            CheckResult.run_id.in_(list(outcomes))
        )
    ):
        outcomes[run_id][ref] = outcome
    return [
        RunOutcomes(str(run.id), run.tool, _aware(run.executed_at), outcomes[run.id])
        for run in runs
    ]


def build_overview(session: Session, tenant: Tenant, at: datetime) -> Overview:
    at = _aware(at)
    window_start = at - timedelta(days=WINDOW_DAYS)

    frameworks = list(session.scalars(select(Framework).order_by(Framework.name)))
    postures: list[FrameworkPosture] = []
    stale_rulings: list[StaleRuling] = []
    for framework in frameworks:
        dockets = framework_dockets(session, tenant, framework, at)
        counts: Counter[str] = Counter(dict.fromkeys(STATUS_ORDER, 0))
        counts.update(d.status.status for d in dockets)
        counts["stale"] = sum(1 for d in dockets if d.status.stale)
        postures.append(FrameworkPosture(framework, dict(counts)))
        stale_rulings.extend(
            StaleRuling(framework, d)
            for d in dockets
            if d.ruling is not None and d.ruling.state.status == "stale"
        )

    tools: list[ToolPosture] = []
    drift_runs: list[CollectionRun] = []
    used_optional = set(
        session.scalars(
            select(CollectionRun.tool)
            .where(
                CollectionRun.tenant_id == tenant.id,
                CollectionRun.tool.in_(OPTIONAL_TOOLS),
                CollectionRun.executed_at <= at,
            )
            .distinct()
        )
    )
    for tool in (*TOOLS, *(t for t in OPTIONAL_TOOLS if t in used_optional)):
        base = select(CollectionRun).where(
            CollectionRun.tenant_id == tenant.id,
            CollectionRun.tool == tool,
            CollectionRun.executed_at <= at,
        )
        in_window = list(
            session.scalars(
                base.where(CollectionRun.executed_at > window_start).order_by(
                    CollectionRun.executed_at
                )
            )
        )
        before = session.scalar(
            base.where(CollectionRun.executed_at <= window_start)
            .order_by(CollectionRun.executed_at.desc())
            .limit(1)
        )
        latest = in_window[-1] if in_window else before
        counts_by_outcome: dict[str, int] = {}
        if latest is not None:
            counts_by_outcome = dict(
                Counter(
                    session.scalars(
                        select(CheckResult.outcome).where(CheckResult.run_id == latest.id)
                    )
                )
            )
        coverage = day_coverage(
            [_aware(r.executed_at) for r in in_window], end=at, days=WINDOW_DAYS
        )
        tools.append(ToolPosture(tool, latest, counts_by_outcome, coverage))
        drift_runs.extend(([before] if before is not None else []) + in_window)

    events = [
        e
        for e in drift_events(runs_with_outcomes(session, drift_runs))
        if e.executed_at > window_start
    ][:DRIFT_LIMIT]
    titles = {
        c.check_ref: c.title
        for c in session.scalars(
            select(Check).where(Check.check_ref.in_({e.check_ref for e in events}))
        )
    }

    attention: list[ExceptionAttention] = []
    for exc, control, framework in session.execute(
        select(ControlException, Control, Framework)
        .join(Control, ControlException.control_id == Control.id)
        .join(Framework, Control.framework_id == Framework.id)
        .where(ControlException.tenant_id == tenant.id)
        .order_by(ControlException.expires_at)
    ):
        state = exception_state(exc, at)
        expires = _aware(exc.expires_at)
        soon = state == "active" and expires <= at + timedelta(days=EXPIRY_HORIZON_DAYS)
        recent = state == "expired" and expires > window_start
        if soon or recent:
            attention.append(ExceptionAttention(exc, control, framework, state))

    return Overview(tenant, at, postures, tools, events, titles, stale_rulings, attention)
