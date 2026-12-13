"""Daily control status and measured period coverage (Phase 8)."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.history import ControlTimeline, control_timelines
from adjudicator.models import CollectionRun, Control, Framework, Tenant
from adjudicator.period import Period
from adjudicator.status import ManualEvidence
from adjudicator.timeline import (
    ExceptionWindow,
    ResultPoint,
    check_tool,
    coverage,
    daily_statuses,
)

START = date(2026, 9, 1)
NOW = datetime(2026, 11, 30, 9, tzinfo=UTC)
STORY = Period(date(2026, 9, 1), date(2026, 11, 29))


def at(day: int, hour: int = 6) -> datetime:
    """Day n of the period (day 1 is 2026-09-01)."""
    return datetime(2026, 9, 1, hour, tzinfo=UTC) + timedelta(days=day - 1)


def days(n: int) -> list[date]:
    return [START + timedelta(days=i) for i in range(n)]


# ------------------------------------------------------------------ pure


def test_days_without_a_run_are_unknown_not_carried_forward() -> None:
    results = [ResultPoint("maester:MT.1007", "pass", at(d)) for d in (1, 2, 4)]
    out = daily_statuses(
        check_refs=["maester:MT.1007"],
        results=results,
        run_times={"maester": [at(1), at(2), at(4)]},
        days=days(4),
        freshness_days=7,
        now=NOW,
    )
    assert [d.status for d in out] == ["satisfied", "satisfied", "unknown", "satisfied"]
    assert out[2].reasons == ("No Maester run on this day.",)


def test_any_mapped_tool_running_makes_the_day_observed() -> None:
    refs = ["maester:MT.1007", "scuba:MS.AAD.3.1v1"]
    results = [
        ResultPoint("scuba:MS.AAD.3.1v1", "pass", at(1)),
        ResultPoint("maester:MT.1007", "pass", at(1)),
        ResultPoint("maester:MT.1007", "fail", at(2)),
    ]
    out = daily_statuses(
        check_refs=refs,
        results=results,
        # ScubaGear ran on day 1 only; Maester on days 1 and 2; nothing on day 3.
        run_times={"maester": [at(1), at(2)], "scubagear": [at(1)]},
        days=days(3),
        freshness_days=7,
        now=NOW,
    )
    assert [d.status for d in out] == ["satisfied", "failing", "unknown"]
    assert out[2].reasons == ("No Maester or ScubaGear run on this day.",)


def test_a_satisfied_day_on_old_evidence_counts_as_stale() -> None:
    refs = ["maester:MT.1007", "scuba:MS.AAD.3.1v1"]
    results = [ResultPoint("scuba:MS.AAD.3.1v1", "pass", at(1))] + [
        ResultPoint("maester:MT.1007", "pass", at(d)) for d in range(1, 11)
    ]
    out = daily_statuses(
        check_refs=refs,
        results=results,
        run_times={"maester": [at(d) for d in range(1, 11)], "scubagear": [at(1)]},
        days=days(10),
        freshness_days=7,
        now=NOW,
    )
    # By the end of day 8, the ScubaGear result from 06:00 on day 1 is over 7 days old.
    assert [d.status for d in out] == ["satisfied"] * 7 + ["stale"] * 3
    assert "older than 7 days" in out[7].reasons[0]


def test_exceptions_manual_evidence_and_unmapped_controls() -> None:
    ref = "scuba:MS.AAD.1.1v1"
    results = [ResultPoint(ref, "fail", at(d)) for d in (1, 2, 3)]
    window = ExceptionWindow(at(2, 0), at(3, 0), "IT lead (fictional)")
    out = daily_statuses(
        check_refs=[ref],
        results=results,
        run_times={"scubagear": [at(d) for d in (1, 2, 3)]},
        days=days(3),
        freshness_days=7,
        now=NOW,
        exceptions=[window],
    )
    assert [d.status for d in out] == ["failing", "excepted", "failing"]

    manual_only = daily_statuses(
        check_refs=[],
        results=[],
        run_times={"maester": [at(1)]},
        days=days(1),
        freshness_days=7,
        now=NOW,
        manual=[ManualEvidence("a" * 64, "Policy (fictional)", at(1, 0))],
    )
    assert manual_only[0].status == "unknown"
    assert manual_only[0].reasons == ("No checks are mapped to this control.",)


def test_today_counts_only_up_to_now() -> None:
    ref = "maester:MT.1007"
    out = daily_statuses(
        check_refs=[ref],
        results=[ResultPoint(ref, "pass", at(1, 6)), ResultPoint(ref, "fail", at(2, 18))],
        run_times={"maester": [at(1, 6), at(2, 18)]},
        days=days(2),
        freshness_days=7,
        now=at(2, 9),
    )
    # The run at 18:00 on day 2 hasn't happened yet at 09:00.
    assert [d.status for d in out] == ["satisfied", "unknown"]


def test_coverage_line() -> None:
    ref = "maester:MT.1007"
    outcomes = {1: "pass", 2: "pass", 3: "fail", 5: "pass"}
    out = daily_statuses(
        check_refs=[ref],
        results=[ResultPoint(ref, o, at(d)) for d, o in outcomes.items()],
        run_times={"maester": [at(d) for d in outcomes]},
        days=days(5),
        freshness_days=7,
        now=NOW,
    )
    cov = coverage(out)
    assert (cov.days, cov.of("satisfied"), cov.of("failing"), cov.of("unknown")) == (5, 3, 1, 1)
    assert cov.line == "Satisfied on 3 of 5 days · Failing 1 · Unknown 1"
    assert sum(cov.counts.values()) == cov.days


def test_check_tool() -> None:
    assert check_tool("maester:MT.1007") == "maester"
    assert check_tool("scuba:MS.AAD.3.1v1") == "scubagear"


@settings(max_examples=150, deadline=None)
@given(
    ran=st.lists(st.booleans(), min_size=1, max_size=30),
    outcomes=st.lists(
        st.sampled_from(["pass", "fail", "warn", "not_applicable", "skipped"]),
        min_size=30,
        max_size=30,
    ),
    freshness=st.integers(min_value=1, max_value=10),
)
def test_no_day_without_a_run_is_ever_satisfied(
    ran: list[bool], outcomes: list[str], freshness: int
) -> None:
    ref = "maester:MT.1007"
    run_days = [i + 1 for i, did in enumerate(ran) if did]
    out = daily_statuses(
        check_refs=[ref],
        results=[ResultPoint(ref, outcomes[d - 1], at(d)) for d in run_days],
        run_times={"maester": [at(d) for d in run_days]},
        days=days(len(ran)),
        freshness_days=freshness,
        now=NOW,
    )
    for i, day_status in enumerate(out):
        if not ran[i]:
            assert day_status.status == "unknown"
    cov = coverage(out)
    assert cov.of("unknown") == ran.count(False)
    assert cov.of("satisfied") <= ran.count(True)


# ------------------------------------------------------------------ fixture story


@pytest.fixture
def story(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_exceptions(session, data_dir, demo.FIXTURE_DIR)
    return session


def _timelines(session: Session, framework: str) -> dict[str, ControlTimeline]:
    tenant = session.scalars(select(Tenant)).one()
    fw = session.scalars(select(Framework).where(Framework.key == framework)).one()
    controls = list(session.scalars(select(Control).where(Control.framework_id == fw.id)))
    found = control_timelines(session, tenant, controls, STORY, now=NOW)
    return {t.control.ref: t for t in found.values()}


def test_story_coverage_is_exact(story: Session) -> None:
    nist = _timelines(story, "nist-csf-2")
    # MFA off on days 31-33, the ScubaGear MFA check failing from the day-33 run
    # until the next weekly run, legacy authentication failing from day 52, and the
    # collection outage on days 60-64. MS.EXO.3.1v1 always needs a manual check and
    # MT.1012 never has a result, so this control is never Satisfied.
    assert nist["PR.AA-03"].coverage.line == (
        "Satisfied on 0 of 90 days · Partial 42 · Failing 43 · Unknown 5"
    )
    # Its ScubaGear check is older than 7 days after the outage (days 65-67).
    assert nist["PR.AA-02"].coverage.line == (
        "Satisfied on 78 of 90 days · Stale 3 · Partial 4 · Unknown 5"
    )
    assert nist["PR.IR-03"].coverage.line == "Satisfied on 85 of 90 days · Unknown 5"
    # ScubaGear runs weekly, so a ScubaGear-only control is unknown on 78 days.
    assert nist["PR.DS-01"].coverage.line == "Satisfied on 12 of 90 days · Unknown 78"

    scuba = _timelines(story, "cisa-scuba")
    # Legacy auth fails from the day-54 run; the exception covers 22 Oct to 21 Nov.
    legacy = scuba["MS.AAD.1.1v1"]
    assert legacy.coverage.line == (
        "Satisfied on 7 of 90 days · Failing 2 · Excepted 3 · Unknown 78"
    )
    assert [d.day.isoformat() for d in legacy.days if d.status == "excepted"] == [
        "2026-10-24",
        "2026-11-07",
        "2026-11-14",
    ]


def test_story_unknown_days_are_exactly_the_days_without_a_run(story: Session) -> None:
    run_days: dict[str, set[date]] = defaultdict(set)
    for run in story.scalars(select(CollectionRun)):
        run_days[run.tool].add(run.executed_at.date())
    for framework in ("nist-csf-2", "cisa-scuba", "cis-m365"):
        for timeline in _timelines(story, framework).values():
            if not timeline.check_refs:
                continue
            tools = {check_tool(r) for r in timeline.check_refs}
            for d in timeline.days:
                observed = any(d.day in run_days[t] for t in tools)
                assert (d.status != "unknown") == observed, (timeline.control.ref, d)


def test_story_drift_events_link_both_runs(story: Session) -> None:
    events = _timelines(story, "nist-csf-2")["PR.AA-03"].events
    assert [(e.executed_at.date().isoformat(), e.check_ref, e.before, e.after) for e in events] == [
        ("2026-10-24", "scuba:MS.AAD.1.1v1", "pass", "fail"),
        ("2026-10-22", "maester:MT.1033", "pass", "fail"),
        ("2026-10-22", "maester:MT.1009", "pass", "fail"),
        ("2026-10-10", "scuba:MS.AAD.3.2v2", "fail", "pass"),
        ("2026-10-04", "maester:MT.1007", "fail", "pass"),
        ("2026-10-03", "scuba:MS.AAD.3.2v2", "pass", "fail"),
        ("2026-10-01", "maester:MT.1007", "pass", "fail"),
    ]
    runs = {str(r.id): r for r in story.scalars(select(CollectionRun))}
    for e in events:
        before, after = runs[e.previous_run_id], runs[e.run_id]
        assert before.tool == after.tool == check_tool(e.check_ref)
        assert before.executed_at < after.executed_at


# ------------------------------------------------------------------ API


def test_timeline_api(story: Session, client: TestClient) -> None:
    url = "/api/dockets/nist-csf-2/controls/PR.AA-03/timeline"
    body = client.get(url, params={"from": "2026-09-01", "to": "2026-11-29"}).json()
    assert (body["periodFrom"], body["periodTo"], len(body["days"])) == (
        "2026-09-01",
        "2026-11-29",
        90,
    )
    assert body["coverage"]["line"] == (
        "Satisfied on 0 of 90 days · Partial 42 · Failing 43 · Unknown 5"
    )
    assert body["days"][29] == {
        "day": "2026-09-30",
        "status": "partial",
        "reasons": [
            "MS.EXO.3.1v1 needs a manual check on 2026-09-26.",
            "No result yet for MT.1012.",
        ],
    }
    assert body["days"][59]["status"] == "unknown"
    first = body["changes"][-1]
    assert (first["checkRef"], first["before"], first["after"], first["tool"]) == (
        "maester:MT.1007",
        "pass",
        "fail",
        "maester",
    )
    assert first["title"] and first["runId"] != first["previousRunId"]
    assert first["previousAt"] < first["at"]

    # Default: the 90 days ending today.
    default = client.get(url).json()
    assert len(default["days"]) == 90


@pytest.mark.parametrize(
    ("params", "code", "message"),
    [
        ({"from": "2026-11-02", "to": "2026-11-01"}, 422, "starts after it ends"),
        ({"from": "2026-09-01", "to": "2099-01-01"}, 422, "ends in the future"),
        ({"to": "29/11/2026"}, 422, "must look like 2026-09-01"),
        ({"from": "2025-01-01", "to": "2026-11-01"}, 422, "at most 400"),
    ],
)
def test_timeline_api_errors_are_specific(
    story: Session, client: TestClient, params: dict[str, str], code: int, message: str
) -> None:
    response = client.get("/api/dockets/nist-csf-2/controls/PR.AA-03/timeline", params=params)
    assert response.status_code == code
    assert message in response.json()["detail"]
    missing = client.get("/api/dockets/nist-csf-2/controls/XX.99/timeline")
    assert missing.status_code == 404
