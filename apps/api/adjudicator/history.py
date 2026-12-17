"""Load what control timelines need from the database, then hand it to ``timeline``.

The rules live in the pure modules (``timeline``, ``status``, ``drift``); this
module only queries.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adjudicator import documents_store, witnesses
from adjudicator.config import get_settings
from adjudicator.dockets import _exceptions, _manual, _manual_evidence, approved_checks
from adjudicator.drift import DriftEvent, drift_events
from adjudicator.models import CheckResult, CollectionRun, Control, Tenant
from adjudicator.overview import runs_with_outcomes
from adjudicator.period import Period
from adjudicator.timeline import (
    Coverage,
    DayStatus,
    ExceptionWindow,
    ResultPoint,
    coverage,
    daily_statuses,
)


@dataclass(frozen=True)
class ControlTimeline:
    control: Control
    check_refs: tuple[str, ...]
    days: tuple[DayStatus, ...]
    coverage: Coverage
    events: tuple[DriftEvent, ...]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _period_runs(
    session: Session, tenant_id: uuid.UUID, period: Period, until: datetime
) -> list[CollectionRun]:
    """Runs in the period, plus each tool's last run before it (for the first change)."""
    in_period = list(
        session.scalars(
            select(CollectionRun)
            .where(
                CollectionRun.tenant_id == tenant_id,
                CollectionRun.executed_at >= period.start_at,
                CollectionRun.executed_at <= until,
            )
            .order_by(CollectionRun.executed_at)
        )
    )
    before = (
        select(CollectionRun.tool, func.max(CollectionRun.executed_at).label("last"))
        .where(
            CollectionRun.tenant_id == tenant_id,
            CollectionRun.executed_at < period.start_at,
        )
        .group_by(CollectionRun.tool)
        .subquery()
    )
    earlier = list(
        session.scalars(
            select(CollectionRun)
            .join(
                before,
                (before.c.tool == CollectionRun.tool)
                & (before.c.last == CollectionRun.executed_at),
            )
            .where(CollectionRun.tenant_id == tenant_id)
        )
    )
    return earlier + in_period


def control_timelines(
    session: Session,
    tenant: Tenant,
    controls: Sequence[Control],
    period: Period,
    *,
    now: datetime,
) -> dict[uuid.UUID, ControlTimeline]:
    """Daily status, coverage and check changes for each control over ``period``."""
    now = _aware(now)
    # Inclusive: the last microsecond of the period, or now if that's earlier.
    until = min(period.end_at - timedelta(microseconds=1), now)
    ids = [c.id for c in controls]
    checks = approved_checks(session, ids)
    witness = witnesses.load(get_settings().catalog_dir)
    groups_by_check = witness.by_check()
    mapped_refs = {ref for found in checks.values() for ref in found}
    refs = sorted(mapped_refs | witness.related(mapped_refs))

    points: list[ResultPoint] = []
    if refs:
        for ref, outcome, result_id, executed_at in session.execute(
            select(
                CheckResult.check_ref,
                CheckResult.outcome,
                CheckResult.id,
                CollectionRun.executed_at,
            )
            .join(CollectionRun, CheckResult.run_id == CollectionRun.id)
            .where(
                CollectionRun.tenant_id == tenant.id,
                CheckResult.check_ref.in_(refs),
                CollectionRun.executed_at <= until,
            )
        ):
            points.append(ResultPoint(ref, outcome, _aware(executed_at), str(result_id)))

    runs = _period_runs(session, tenant.id, period, until)
    run_times: dict[str, list[datetime]] = defaultdict(list)
    for run in runs:
        when = _aware(run.executed_at)
        if when >= period.start_at:
            run_times[run.tool].append(when)
    events = [
        e
        for e in drift_events(runs_with_outcomes(session, runs))
        if period.start_at <= _aware(e.executed_at) <= until
    ]

    manual = _manual(session, tenant.id, ids, until)
    docs = documents_store.evidence_for(session, tenant.id, ids, until)
    exceptions = _exceptions(session, tenant.id, ids)
    days = period.each_day()
    out: dict[uuid.UUID, ControlTimeline] = {}
    for control in controls:
        mapped = checks.get(control.id, [])
        statuses = daily_statuses(
            check_refs=mapped,
            results=points,
            run_times=run_times,
            days=days,
            freshness_days=control.freshness_days,
            now=now,
            manual=_manual_evidence(manual.get(control.id, [])) + docs.get(control.id, []),
            exceptions=[
                ExceptionWindow(_aware(e.starts_at), _aware(e.expires_at), e.owner_name)
                for e in exceptions.get(control.id, [])
            ],
            witness_groups=groups_by_check,
        )
        wanted = set(mapped)
        out[control.id] = ControlTimeline(
            control,
            tuple(mapped),
            tuple(statuses),
            coverage(statuses),
            tuple(e for e in events if e.check_ref in wanted),
        )
    return out
