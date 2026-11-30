"""Run diffs, drift events and day coverage (pure)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from adjudicator.drift import RunOutcomes, cadence, day_coverage, diff_runs, drift_events

T0 = datetime(2026, 10, 1, 6, tzinfo=UTC)


def run(n: int, outcomes: dict[str, str], tool: str = "maester") -> RunOutcomes:
    return RunOutcomes(f"run-{tool}-{n}", tool, T0 + timedelta(days=n), outcomes)


def test_diff_names_new_fails_new_passes_and_check_changes() -> None:
    before = run(
        0,
        {
            "MT.1007": "pass",
            "MT.1009": "fail",
            "MT.1032": "pass",
            "MT.1040": "pass",
            "MT.1050": "warn",
        },
    )
    after = run(
        1,
        {
            "MT.1007": "fail",
            "MT.1009": "pass",
            "MT.1032": "warn",
            "MT.1050": "warn",
            "MT.1060": "pass",
        },
    )
    diff = diff_runs(before, after)
    assert [(c.check_ref, c.before, c.after) for c in diff.of("new_fail")] == [
        ("MT.1007", "pass", "fail")
    ]
    assert [c.check_ref for c in diff.of("new_pass")] == ["MT.1009"]
    assert [c.check_ref for c in diff.of("changed")] == ["MT.1032"]
    assert [c.check_ref for c in diff.of("new_check")] == ["MT.1060"]
    assert [c.check_ref for c in diff.of("removed_check")] == ["MT.1040"]
    assert diff.unchanged == 1
    with pytest.raises(ValueError, match="same tool"):
        diff_runs(before, run(1, {}, tool="scubagear"))


def test_drift_events_are_consecutive_per_tool_and_newest_first() -> None:
    runs = [
        run(0, {"MT.1007": "pass", "MT.1012": "pass"}),
        run(1, {"MT.1007": "fail", "MT.1012": "skipped"}),
        run(2, {"MT.1007": "fail", "MT.1012": "pass"}),
        run(4, {"MT.1007": "pass", "MT.1099": "fail"}),
        run(3, {"MS.AAD.1.1v1": "pass"}, tool="scubagear"),
        run(10, {"MS.AAD.1.1v1": "fail"}, tool="scubagear"),
    ]
    events = drift_events(runs)
    assert [(e.check_ref, e.before, e.after, e.executed_at.day) for e in events] == [
        ("MS.AAD.1.1v1", "pass", "fail", 11),
        ("MT.1007", "fail", "pass", 5),
        ("MT.1007", "pass", "fail", 2),
    ]
    assert events[0].is_regression and not events[1].is_regression
    assert events[0].previous_executed_at.day == 4
    assert len(drift_events(runs, limit=1)) == 1


@given(
    st.lists(
        st.dictionaries(
            st.sampled_from(["A", "B", "C"]), st.sampled_from(["pass", "fail", "warn", "skipped"])
        ),
        max_size=8,
    )
)
def test_drift_count_matches_pairwise_diffs(series: list[dict[str, str]]) -> None:
    runs = [run(i, outcomes) for i, outcomes in enumerate(series)]
    expected = sum(
        1
        for a, b in pairwise(runs)
        for c in diff_runs(a, b).changes
        if c.kind in ("new_fail", "new_pass", "changed") and "skipped" not in (c.before, c.after)
    )
    assert len(drift_events(runs)) == expected


def test_day_coverage_counts_unknown_days() -> None:
    end = datetime(2026, 11, 29, 23, tzinfo=UTC)
    runs = [datetime(2026, 11, d, 6, tzinfo=UTC) for d in range(1, 30) if d not in (10, 11, 12)]
    coverage = day_coverage(runs, end=end, days=30)
    assert coverage.days == 30 and coverage.collected == 26 and coverage.unknown == 4
    assert coverage.missing_days == (
        date(2026, 10, 31),
        date(2026, 11, 10),
        date(2026, 11, 11),
        date(2026, 11, 12),
    )
    with pytest.raises(ValueError):
        day_coverage(runs, end=end, days=0)


def test_cadence_names_only_gaps_longer_than_usual() -> None:
    start, end = date(2026, 9, 1), date(2026, 9, 30)
    daily = [start + timedelta(days=n) for n in range(30) if n not in (9, 20, 21)]
    result = cadence(daily, start=start, end=end)
    assert result.usual_days == 1
    assert result.long_gaps == (
        (date(2026, 9, 10), date(2026, 9, 10)),
        (date(2026, 9, 21), date(2026, 9, 22)),
    )

    weekly = [date(2026, 9, 3), date(2026, 9, 10), date(2026, 9, 17), date(2026, 10, 1)]
    result = cadence(weekly, start=start, end=date(2026, 10, 1))
    assert result.usual_days == 7
    assert result.long_gaps == ((date(2026, 9, 18), date(2026, 9, 30)),)


def test_cadence_without_enough_runs_treats_every_empty_stretch_as_a_gap() -> None:
    start, end = date(2026, 9, 1), date(2026, 9, 10)
    assert cadence([], start=start, end=end).long_gaps == ((start, end),)
    one = cadence([date(2026, 9, 5)], start=start, end=end)
    assert one.usual_days is None
    assert one.long_gaps == ((start, date(2026, 9, 4)), (date(2026, 9, 6), end))
