"""Control status rules (docs/statuses.md) and ruling fingerprints."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from adjudicator.status import (
    ActiveException,
    CheckEvidence,
    ManualEvidence,
    compute_status,
    describe_changes,
    evidence_fingerprint,
    outcome_since,
)

AT = datetime(2026, 11, 29, 12, tzinfo=UTC)
FRESH = AT - timedelta(days=1)
OLD = AT - timedelta(days=30)
OUTCOMES = ("pass", "fail", "warn", "manual", "error", "not_applicable", "skipped", None)
DOC = ManualEvidence("d" * 64, "Access policy v3", AT - timedelta(days=2))
EXC = ActiveException(AT + timedelta(days=10), "IT lead (fictional)")


def _checks(outcomes: tuple[str | None, ...], when: datetime = FRESH) -> list[CheckEvidence]:
    return [
        CheckEvidence(
            f"maester:MT.10{i:02d}",
            outcome,
            when if outcome else None,
            f"r{i}" if outcome else None,
        )
        for i, outcome in enumerate(outcomes)
    ]


def expected(outcomes: tuple[str | None, ...], *, manual: bool, excepted: bool) -> str:
    """The rules from BUILD_PLAN §4, written independently of the implementation."""
    if excepted:
        return "excepted"
    results = [o for o in outcomes if o not in (None, "skipped")]
    if "fail" in results:
        return "failing"
    if not results:
        return "partial" if manual else "no_evidence"
    if any(o in ("warn", "manual", "error") for o in results) or len(results) < len(outcomes):
        return "partial"
    return "satisfied"


COMBINATIONS = [
    (outcomes, manual, excepted)
    for size in range(4)
    for outcomes in itertools.product(OUTCOMES, repeat=size)
    for manual in (False, True)
    for excepted in (False, True)
]


def test_every_combination_has_the_documented_status() -> None:
    # 0 to 3 mapped checks x 8 outcomes x manual evidence x exception: 2,340 cases.
    assert len(COMBINATIONS) == 4 * (1 + 8 + 64 + 512)
    for outcomes, manual, excepted in COMBINATIONS:
        result = compute_status(
            _checks(outcomes),
            at=AT,
            freshness_days=7,
            manual=[DOC] if manual else [],
            exception=EXC if excepted else None,
        )
        assert result.status == expected(outcomes, manual=manual, excepted=excepted), (
            outcomes,
            manual,
            excepted,
        )
        assert result.reasons, "every status comes with a reason"
        assert not result.stale


@given(
    outcomes=st.lists(st.sampled_from(OUTCOMES), max_size=8).map(tuple),
    manual=st.booleans(),
    excepted=st.booleans(),
    ages=st.lists(st.integers(min_value=0, max_value=60), min_size=8, max_size=8),
    freshness=st.integers(min_value=1, max_value=60),
)
def test_status_and_staleness_properties(
    outcomes: tuple[str | None, ...],
    manual: bool,
    excepted: bool,
    ages: list[int],
    freshness: int,
) -> None:
    checks = [
        CheckEvidence(
            f"scuba:MS.AAD.{i}.1v1",
            outcome,
            AT - timedelta(days=ages[i]) if outcome else None,
        )
        for i, outcome in enumerate(outcomes)
    ]
    result = compute_status(
        checks,
        at=AT,
        freshness_days=freshness,
        manual=[DOC] if manual else [],
        exception=EXC if excepted else None,
    )
    assert result.status == expected(outcomes, manual=manual, excepted=excepted)
    old = [c for c, age in zip(checks, ages, strict=False) if c.has_result and age > freshness]
    assert result.stale == bool(old)
    assert bool(result.stale_reasons) == result.stale
    # Order of checks never changes the answer.
    again = compute_status(
        list(reversed(checks)),
        at=AT,
        freshness_days=freshness,
        manual=[DOC] if manual else [],
        exception=EXC if excepted else None,
    )
    assert again == result


def test_reasons_name_the_check_and_the_day() -> None:
    failing = compute_status(
        [CheckEvidence("maester:MT.1007", "fail", datetime(2026, 10, 2, 6, tzinfo=UTC))],
        at=AT,
        freshness_days=90,
    )
    assert failing.label == "Failing"
    assert failing.reasons == ("MT.1007 failed in the run on 2026-10-02.",)

    partial = compute_status(
        [CheckEvidence("maester:MT.1032", "warn", FRESH), CheckEvidence("maester:MT.1007")],
        at=AT,
        freshness_days=7,
    )
    assert partial.reasons == (
        "MT.1032 raised a warning on 2026-11-28.",
        "No result yet for MT.1007.",
    )

    none = compute_status([], at=AT, freshness_days=7)
    assert none.status == "no_evidence"
    assert "No approved check mapping" in none.reasons[0]

    excepted = compute_status(
        [CheckEvidence("scuba:MS.AAD.1.1v1", "fail", FRESH)],
        at=AT,
        freshness_days=7,
        exception=EXC,
    )
    assert excepted.reasons == ("Exception owned by IT lead (fictional) until 2026-12-09.",)


def test_stale_overlay_at_the_window_boundary() -> None:
    edge = compute_status(
        [CheckEvidence("scuba:MS.AAD.1.1v1", "pass", AT - timedelta(days=7))],
        at=AT,
        freshness_days=7,
    )
    assert edge.status == "satisfied" and not edge.stale
    past = compute_status(
        [CheckEvidence("scuba:MS.AAD.1.1v1", "pass", AT - timedelta(days=7, seconds=1))],
        at=AT,
        freshness_days=7,
    )
    assert past.status == "satisfied" and past.stale
    assert past.stale_reasons == (
        "Latest result for MS.AAD.1.1v1 is older than 7 days (oldest from 2026-11-22).",
    )


def test_skipped_latest_result_is_no_result_not_an_older_pass() -> None:
    result = compute_status(
        [CheckEvidence("maester:MT.1007", "skipped", FRESH)], at=AT, freshness_days=7
    )
    assert result.status == "no_evidence"


def test_freshness_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        compute_status([], at=AT, freshness_days=0)


# ------------------------------------------------------------ fingerprints


def test_fingerprint_ignores_new_runs_with_the_same_outcome() -> None:
    first = evidence_fingerprint([CheckEvidence("maester:MT.1007", "pass", OLD, "run-1")], [DOC])
    later = evidence_fingerprint([CheckEvidence("maester:MT.1007", "pass", FRESH, "run-2")], [DOC])
    assert first.fingerprint == later.fingerprint
    assert first.snapshot[0]["resultId"] == "run-1"
    assert describe_changes(first.snapshot, later.snapshot) is None


def test_fingerprint_changes_and_says_why() -> None:
    before = evidence_fingerprint(
        [
            CheckEvidence("scuba:MS.AAD.3.1v1", "pass", OLD, "a"),
            CheckEvidence("maester:MT.1007", "pass", OLD, "b"),
        ]
    )
    after = evidence_fingerprint(
        [
            CheckEvidence("scuba:MS.AAD.3.1v1", "fail", datetime(2026, 10, 2, tzinfo=UTC), "c"),
            CheckEvidence("maester:MT.1007", "pass", FRESH, "d"),
        ],
        [DOC],
    )
    assert before.fingerprint != after.fingerprint
    assert describe_changes(before.snapshot, after.snapshot) == (
        "MS.AAD.3.1v1 changed from pass to fail on 2026-10-02; "
        "manual evidence “Access policy v3” was added."
    )


def test_fingerprint_is_order_independent_and_tracks_mapping_changes() -> None:
    a = CheckEvidence("maester:MT.1007", "pass", FRESH, "x")
    b = CheckEvidence("maester:MT.1009", "fail", FRESH, "y")
    assert evidence_fingerprint([a, b]).fingerprint == evidence_fingerprint([b, a]).fingerprint
    only_a = evidence_fingerprint([a])
    both = evidence_fingerprint([a, b])
    assert only_a.fingerprint != both.fingerprint
    assert describe_changes(only_a.snapshot, both.snapshot) == (
        "MT.1009 was mapped to this control after the ruling."
    )
    assert describe_changes(both.snapshot, only_a.snapshot) == (
        "MT.1009 is no longer mapped to this control."
    )
    skipped = evidence_fingerprint([CheckEvidence("maester:MT.1007", "skipped", FRESH, "z")])
    nothing = evidence_fingerprint([CheckEvidence("maester:MT.1007")])
    assert skipped.fingerprint == nothing.fingerprint


def test_a_change_is_dated_when_the_new_outcome_began() -> None:
    oct1, oct2 = datetime(2026, 10, 1, 6, tzinfo=UTC), datetime(2026, 10, 2, 6, tzinfo=UTC)
    before = evidence_fingerprint([CheckEvidence("maester:MT.1007", "pass", OLD, "a")])
    after = evidence_fingerprint([CheckEvidence("maester:MT.1007", "fail", oct2, "c")])
    began = outcome_since([("fail", oct2), ("fail", oct1), ("pass", OLD)])
    assert began == oct1
    assert describe_changes(before.snapshot, after.snapshot, {"maester:MT.1007": began}) == (
        "MT.1007 changed from pass to fail on 2026-10-01."
    )
    assert outcome_since([]) is None
    assert outcome_since([("fail", oct2)]) == oct2
    assert outcome_since([("fail", oct2), ("pass", oct1), ("fail", OLD)]) == oct2


def test_optional_sources_count_only_once_collected() -> None:
    from adjudicator.status import relevant_checks

    refs = ["maester:CIS.M365.1.1.1", "prowler:entra_admin_users_cloud_only"]
    # A tenant that never ran Prowler isn't held to Prowler's checks...
    assert relevant_checks(refs, {"maester"}) == ["maester:CIS.M365.1.1.1"]
    # ...until it collects from Prowler.
    assert relevant_checks(refs, {"maester", "prowler"}) == refs
    # Core sources are never dropped, even before their first run.
    assert relevant_checks(["scuba:MS.AAD.1.1v1"], set()) == ["scuba:MS.AAD.1.1v1"]
    # Only optional checks and no collection: keep them, so the control reads "No results yet".
    assert relevant_checks(["prowler:x"], set()) == ["prowler:x"]


def test_optional_source_checks_count_once_they_report() -> None:
    from adjudicator.status import relevant_checks

    refs = [
        "maester:MT.1007",
        "tcm:microsoft.entra.conditionalaccesspolicy",
        "tcm:microsoft.exchange.sharedmailbox",
    ]
    # TCM collected, but shared mailboxes aren't in any baseline: not missing evidence.
    reported = {"maester:MT.1007", "tcm:microsoft.entra.conditionalaccesspolicy"}
    assert relevant_checks(refs, {"maester", "tcm"}, reported) == refs[:2]
    # Without TCM, no TCM check counts, reported or not.
    assert relevant_checks(refs, {"maester"}, reported) == refs[:1]
    # Nothing left: keep everything so the control reads "No results yet".
    assert relevant_checks(["tcm:microsoft.exchange.sharedmailbox"], {"tcm"}, set()) == [
        "tcm:microsoft.exchange.sharedmailbox"
    ]
