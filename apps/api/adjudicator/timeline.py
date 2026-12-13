"""Daily control status over a period, and measured period coverage. Pure: no database.

A day has a status only if a tool with checks mapped to the control ran that
day (UTC). Every other day is **unknown**: never interpolated from the days
around it, and never counted as satisfied. The rules are in ``docs/statuses.md``
and ADR 0011.
"""

from __future__ import annotations

import bisect
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Literal

from adjudicator.status import (
    ActiveException,
    CheckEvidence,
    ManualEvidence,
    WitnessGroup,
    check_tool,
    compute_status,
    control_disagreements,
    relevant_checks,
)

DayStatusName = Literal[
    "satisfied", "stale", "conflicting", "partial", "failing", "excepted", "no_evidence", "unknown"
]
# The order coverage is reported in: the claim first, then what undermines it.
COVERAGE_ORDER: Final[tuple[DayStatusName, ...]] = (
    "satisfied",
    "stale",
    "conflicting",
    "partial",
    "failing",
    "excepted",
    "no_evidence",
    "unknown",
)
DAY_LABELS: Final[dict[str, str]] = {
    "satisfied": "Satisfied",
    "stale": "Stale",
    "conflicting": "Conflicting",
    "partial": "Partial",
    "failing": "Failing",
    "excepted": "Excepted",
    "no_evidence": "No evidence",
    "unknown": "Unknown",
}
TOOL_LABELS: Final[dict[str, str]] = {
    "maester": "Maester",
    "scubagear": "ScubaGear",
    "prowler": "Prowler",
    "tcm": "Microsoft TCM",
}


@dataclass(frozen=True)
class ResultPoint:
    check_ref: str
    outcome: str
    executed_at: datetime
    result_id: str = ""


@dataclass(frozen=True)
class ExceptionWindow:
    starts_at: datetime
    expires_at: datetime
    owner_name: str


@dataclass(frozen=True)
class DayStatus:
    day: date
    status: DayStatusName
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Coverage:
    days: int
    counts: Mapping[str, int]

    def of(self, status: DayStatusName) -> int:
        return self.counts.get(status, 0)

    @property
    def line(self) -> str:
        """E.g. "Satisfied on 84 of 90 days · Failing 3 · Unknown 3"."""
        parts = [f"Satisfied on {self.of('satisfied')} of {self.days} days"]
        parts += [f"{DAY_LABELS[s]} {self.of(s)}" for s in COVERAGE_ORDER[1:] if self.of(s) > 0]
        return " · ".join(parts)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _end_of(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC) - timedelta(
        microseconds=1
    )


def _tool_list(tools: Iterable[str]) -> str:
    names = [TOOL_LABELS.get(t, t) for t in sorted(tools)]
    return " or ".join(names)


def daily_statuses(
    *,
    check_refs: Sequence[str],
    results: Iterable[ResultPoint],
    run_times: Mapping[str, Iterable[datetime]],
    days: Sequence[date],
    freshness_days: int,
    now: datetime,
    manual: Sequence[ManualEvidence] = (),
    exceptions: Sequence[ExceptionWindow] = (),
    witness_groups: Mapping[str, Sequence[WitnessGroup]] | None = None,
) -> list[DayStatus]:
    """One status per day, using the same rules as the docket at the end of that day.

    ``run_times`` holds every run time per tool (the tenant's runs, not just the
    control's). A control without mapped checks has no runs to observe it, so
    every day is unknown. A satisfied day whose evidence has gone stale counts
    as Stale, not Satisfied. ``witness_groups`` maps a check to its witness groups;
    ``results`` must then include the results of every check in those groups.
    """
    groups = witness_groups or {}
    witness_refs = sorted(
        {w for ref in check_refs for g in groups.get(ref, ()) for w in g.checks} - set(check_refs)
    )
    now = _aware(now)
    tools = {check_tool(r) for r in check_refs}
    # Only runs that have happened by ``now`` count.
    run_times_all: dict[str, list[datetime]] = {
        tool: [_aware(t) for t in stamps] for tool, stamps in run_times.items()
    }
    run_days: dict[str, set[date]] = {
        tool: {t.astimezone(UTC).date() for t in stamps if t <= now}
        for tool, stamps in run_times_all.items()
    }
    by_check: dict[str, list[ResultPoint]] = {ref: [] for ref in (*check_refs, *witness_refs)}
    for point in results:
        if point.check_ref in by_check:
            by_check[point.check_ref].append(point)
    times: dict[str, list[datetime]] = {}
    for ref, points in by_check.items():
        points.sort(key=lambda p: _aware(p.executed_at))
        times[ref] = [_aware(p.executed_at) for p in points]

    out: list[DayStatus] = []
    for day in days:
        at = min(_end_of(day), now)
        collected = {t for t, stamps in run_times_all.items() if any(s <= at for s in stamps)}
        collected.update(
            check_tool(ref) for ref, stamps in times.items() if stamps and stamps[0] <= at
        )
        reported = {ref for ref, stamps in times.items() if stamps and stamps[0] <= at}
        day_refs = relevant_checks(check_refs, collected, reported)
        tools = {check_tool(r) for r in day_refs}
        ran = sorted(t for t in tools if day in run_days.get(t, set()))
        if not tools:
            out.append(DayStatus(day, "unknown", ("No checks are mapped to this control.",)))
            continue
        if not ran or day > now.date():
            out.append(DayStatus(day, "unknown", (f"No {_tool_list(tools)} run on this day.",)))
            continue
        latest: dict[str, CheckEvidence] = {}
        for ref in (*day_refs, *witness_refs):
            index = bisect.bisect_right(times[ref], at) - 1
            if index < 0:
                latest[ref] = CheckEvidence(ref)
            else:
                p = by_check[ref][index]
                latest[ref] = CheckEvidence(ref, p.outcome, p.executed_at, p.result_id)
        evidence = [latest[ref] for ref in day_refs]
        live = [e for e in exceptions if _aware(e.starts_at) <= at < _aware(e.expires_at)]
        active = max(live, key=lambda e: _aware(e.expires_at)) if live else None
        status = compute_status(
            evidence,
            at=at,
            freshness_days=freshness_days,
            manual=[m for m in manual if _aware(m.collected_at) <= at],
            exception=ActiveException(active.expires_at, active.owner_name) if active else None,
            disagreements=control_disagreements(
                evidence, groups, latest, at=at, freshness_days=freshness_days
            )
            if groups
            else (),
        )
        if status.status == "satisfied" and status.stale:
            out.append(DayStatus(day, "stale", status.stale_reasons))
        else:
            out.append(DayStatus(day, status.status, status.reasons))
    return out


def coverage(days: Sequence[DayStatus]) -> Coverage:
    counts: Counter[str] = Counter(dict.fromkeys(COVERAGE_ORDER, 0))
    counts.update(d.status for d in days)
    return Coverage(len(days), dict(counts))
