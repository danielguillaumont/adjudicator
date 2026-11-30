"""Run diffs, drift events and collection-day coverage. Pure: no FastAPI, no database."""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from typing import Literal

PASSING = frozenset({"pass", "not_applicable"})

ChangeKind = Literal["new_fail", "new_pass", "changed", "new_check", "removed_check"]
# Display order: what needs attention first.
CHANGE_ORDER: tuple[ChangeKind, ...] = (
    "new_fail",
    "changed",
    "new_pass",
    "new_check",
    "removed_check",
)


@dataclass(frozen=True)
class RunOutcomes:
    run_id: str
    tool: str
    executed_at: datetime
    outcomes: Mapping[str, str]


@dataclass(frozen=True)
class Change:
    check_ref: str
    kind: ChangeKind
    before: str | None
    after: str | None


@dataclass(frozen=True)
class RunDiff:
    before: RunOutcomes
    after: RunOutcomes
    changes: tuple[Change, ...]
    unchanged: int

    def of(self, kind: ChangeKind) -> list[Change]:
        return [c for c in self.changes if c.kind == kind]


def _kind(before: str, after: str) -> ChangeKind:
    if after == "fail":
        return "new_fail"
    if after in PASSING and before not in PASSING:
        return "new_pass"
    return "changed"


def diff_runs(before: RunOutcomes, after: RunOutcomes) -> RunDiff:
    """What changed from ``before`` to ``after`` (same tool; order as given)."""
    if before.tool != after.tool:
        raise ValueError("Only runs of the same tool can be compared.")
    changes: list[Change] = []
    unchanged = 0
    for ref in sorted(set(before.outcomes) | set(after.outcomes)):
        was, now = before.outcomes.get(ref), after.outcomes.get(ref)
        if was is None:
            changes.append(Change(ref, "new_check", None, now))
        elif now is None:
            changes.append(Change(ref, "removed_check", was, None))
        elif was != now:
            changes.append(Change(ref, _kind(was, now), was, now))
        else:
            unchanged += 1
    return RunDiff(before, after, tuple(changes), unchanged)


@dataclass(frozen=True)
class DriftEvent:
    check_ref: str
    tool: str
    before: str
    after: str
    run_id: str
    executed_at: datetime
    previous_executed_at: datetime
    previous_run_id: str = ""

    @property
    def is_regression(self) -> bool:
        return self.after == "fail" or (self.before in PASSING and self.after not in PASSING)


def drift_events(runs: Iterable[RunOutcomes], *, limit: int | None = None) -> list[DriftEvent]:
    """Outcome changes between consecutive runs of the same tool, newest first.

    New and removed checks are not drift (a tool upgrade adds checks); skipped
    results are ignored on either side because they say nothing about the
    setting.
    """
    by_tool: dict[str, list[RunOutcomes]] = {}
    for run in runs:
        by_tool.setdefault(run.tool, []).append(run)
    events: list[DriftEvent] = []
    for tool_runs in by_tool.values():
        ordered = sorted(tool_runs, key=lambda r: r.executed_at)
        for prev, cur in pairwise(ordered):
            for ref in sorted(set(prev.outcomes) & set(cur.outcomes)):
                was, now = prev.outcomes[ref], cur.outcomes[ref]
                if was != now and "skipped" not in (was, now):
                    events.append(
                        DriftEvent(
                            ref,
                            cur.tool,
                            was,
                            now,
                            cur.run_id,
                            cur.executed_at,
                            prev.executed_at,
                            prev.run_id,
                        )
                    )
    events.sort(key=lambda e: (e.executed_at, e.check_ref), reverse=True)
    return events[:limit] if limit is not None else events


@dataclass(frozen=True)
class DayCoverage:
    """Collection days in a window; days without a run are unknown, never passing."""

    days: int
    collected: int
    missing_days: tuple[date, ...] = field(default_factory=tuple)

    @property
    def unknown(self) -> int:
        return self.days - self.collected


def day_coverage(run_times: Sequence[datetime], *, end: datetime, days: int) -> DayCoverage:
    """UTC calendar days in (end - days, end] that have at least one run."""
    if days <= 0:
        raise ValueError("days must be positive.")
    last = end.astimezone(UTC).date()
    window = [last - timedelta(days=offset) for offset in range(days - 1, -1, -1)]
    seen = {t.astimezone(UTC).date() for t in run_times}
    missing = tuple(d for d in window if d not in seen)
    return DayCoverage(days, days - len(missing), missing)


@dataclass(frozen=True)
class Cadence:
    """How often a tool usually runs, and the gaps longer than that."""

    usual_days: int | None
    long_gaps: tuple[tuple[date, date], ...]


def cadence(run_days: Iterable[date], *, start: date, end: date) -> Cadence:
    """The usual interval between run days in [start, end], and every longer gap.

    A daily tool that misses one day has a gap of one; a weekly tool's normal
    six empty days are not a gap, but a missed week is. With fewer than two
    runs there is no usual interval, and every empty stretch is a gap.
    """
    days = sorted({d for d in run_days if start <= d <= end})
    usual = (
        int(statistics.median_low(b.toordinal() - a.toordinal() for a, b in pairwise(days)))
        if len(days) >= 2
        else None
    )
    bounds = [start - timedelta(days=1), *days, end + timedelta(days=1)]
    gaps = tuple(
        (a + timedelta(days=1), b - timedelta(days=1))
        for a, b in pairwise(bounds)
        if b.toordinal() - a.toordinal() > (usual or 1)
    )
    return Cadence(usual, gaps)
