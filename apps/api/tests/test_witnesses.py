"""Witness agreement (v2 M5): the Conflicting status, witness groups and the report."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from adjudicator import witnesses
from adjudicator.config import get_settings
from adjudicator.status import (
    PASSING,
    ActiveException,
    CheckEvidence,
    WitnessGroup,
    compute_status,
    control_disagreements,
    find_disagreement,
)

AT = datetime(2026, 11, 29, 12, tzinfo=UTC)
FRESH = AT - timedelta(days=1)
OLD = AT - timedelta(days=30)
OUTCOMES = ("pass", "fail", "warn", "manual", "error", "not_applicable", "skipped", None)
EXC = ActiveException(AT + timedelta(days=10), "IT lead (fictional)")
MAPPED = "maester:MT.1007"
WITNESS = "prowler:entra_users_mfa_enabled"
OTHER = "scuba:MS.AAD.3.1v1"
GROUP = WitnessGroup("mfa-all-users", "MFA is required for all users", (MAPPED, WITNESS))
GROUPS = {MAPPED: (GROUP,), WITNESS: (GROUP,)}


def _ev(ref: str, outcome: str | None, fresh: bool) -> CheckEvidence:
    if outcome is None:
        return CheckEvidence(ref)
    return CheckEvidence(ref, outcome, FRESH if fresh else OLD, f"r-{ref}")


def _status(
    mapped: CheckEvidence, witness: CheckEvidence, other: CheckEvidence | None, excepted: bool
) -> str:
    checks = [mapped] + ([other] if other else [])
    evidence = {e.check_ref: e for e in (mapped, witness)}
    found = control_disagreements(checks, GROUPS, evidence, at=AT, freshness_days=7)
    return compute_status(
        checks,
        at=AT,
        freshness_days=7,
        exception=EXC if excepted else None,
        disagreements=found,
    ).status


def expected(
    m: str | None, m_fresh: bool, w: str | None, w_fresh: bool, o: str | None, excepted: bool
) -> str:
    """The documented rules (docs/statuses.md), written independently of status.py."""
    if excepted:
        return "excepted"
    has = {None, "skipped"}
    fm = m if (m not in has and m_fresh) else None
    fw = w if (w not in has and w_fresh) else None
    disagree = (
        fm is not None
        and fw is not None
        and ((fm == "fail" and fw in PASSING) or (fw == "fail" and fm in PASSING))
    )
    contradicted = disagree and fm == "fail"
    if o == "fail" or (m == "fail" and not contradicted):
        return "failing"
    if disagree:
        return "conflicting"
    mapped = [m] if o is None else [m, o]
    results = [x for x in mapped if x not in has]
    if not results:
        return "no_evidence"
    if any(x in ("warn", "manual", "error") for x in results) or len(results) < len(mapped):
        return "partial"
    return "satisfied"


def test_every_witness_combination_has_the_documented_status() -> None:
    cases = 0
    for m, m_fresh, w, w_fresh, excepted in itertools.product(
        OUTCOMES, (True, False), OUTCOMES, (True, False), (False, True)
    ):
        got = _status(_ev(MAPPED, m, m_fresh), _ev(WITNESS, w, w_fresh), None, excepted)
        assert got == expected(m, m_fresh, w, w_fresh, None, excepted), (m, m_fresh, w, w_fresh)
        cases += 1
    assert cases == 8 * 2 * 8 * 2 * 2


@pytest.mark.parametrize("other", ["fail", "pass", "warn"])
def test_an_uncontradicted_failure_still_wins(other: str) -> None:
    got = _status(
        _ev(MAPPED, "fail", True), _ev(WITNESS, "pass", True), _ev(OTHER, other, True), False
    )
    assert got == ("failing" if other == "fail" else "conflicting")


def test_failing_still_names_the_disagreement() -> None:
    mapped, witness, other = (
        _ev(MAPPED, "fail", True),
        _ev(WITNESS, "pass", True),
        _ev(OTHER, "fail", True),
    )
    found = control_disagreements(
        [mapped, other], GROUPS, {MAPPED: mapped, WITNESS: witness}, at=AT, freshness_days=7
    )
    status = compute_status([mapped, other], at=AT, freshness_days=7, disagreements=found)
    assert status.status == "failing"
    assert any("Sources disagree on “MFA is required for all users”" in r for r in status.reasons)


def test_conflicting_reasons_name_both_sides_and_no_precedence() -> None:
    mapped, witness = _ev(MAPPED, "pass", True), _ev(WITNESS, "fail", True)
    found = control_disagreements(
        [mapped], GROUPS, {MAPPED: mapped, WITNESS: witness}, at=AT, freshness_days=7
    )
    status = compute_status([mapped], at=AT, freshness_days=7, disagreements=found)
    assert status.status == "conflicting"
    assert status.reasons[0] == (
        "Sources disagree on “MFA is required for all users”: Prowler entra_users_mfa_enabled "
        "failed on 2026-11-28; Maester MT.1007 passed on 2026-11-28."
    )
    assert status.reasons[-1] == "Neither result takes precedence: compare both runs."


@given(
    a=st.sampled_from(OUTCOMES),
    b=st.sampled_from(OUTCOMES),
    age_a=st.integers(0, 40),
    age_b=st.integers(0, 40),
    freshness=st.integers(1, 30),
)
def test_disagreement_is_symmetric_and_needs_two_fresh_witnesses(
    a: str | None, b: str | None, age_a: int, age_b: int, freshness: int
) -> None:
    ea = CheckEvidence(MAPPED, a, AT - timedelta(days=age_a) if a else None)
    eb = CheckEvidence(WITNESS, b, AT - timedelta(days=age_b) if b else None)
    found = find_disagreement(GROUP, {MAPPED: ea, WITNESS: eb}, at=AT, freshness_days=freshness)
    swapped = WitnessGroup(GROUP.key, GROUP.title, (WITNESS, MAPPED))
    again = find_disagreement(swapped, {MAPPED: ea, WITNESS: eb}, at=AT, freshness_days=freshness)
    assert (found is None) == (again is None)
    if found is not None:
        assert {e.check_ref for e in found.failing} | {e.check_ref for e in found.passing} == {
            MAPPED,
            WITNESS,
        }
        assert age_a <= freshness and age_b <= freshness
        assert {a, b} & {"fail"} and {a, b} & set(PASSING)


def test_one_tool_alone_never_disagrees_with_itself() -> None:
    group = WitnessGroup("g", "G", ("maester:MT.1", "maester:MT.2", "prowler:x"))
    ev = {
        "maester:MT.1": CheckEvidence("maester:MT.1", "fail", FRESH),
        "maester:MT.2": CheckEvidence("maester:MT.2", "pass", FRESH),
    }
    assert find_disagreement(group, ev, at=AT, freshness_days=7) is None


# ------------------------------------------------------------------ the witness file


def test_shipped_witness_file_is_valid_and_sourced() -> None:
    catalog = witnesses.load(get_settings().catalog_dir)
    keys = [g.key for g in catalog.groups]
    assert keys == ["legacy-auth-blocked", "mfa-all-users", "mfa-admins"]
    assert catalog.related(["maester:MT.1009"]) == {
        "maester:MT.1009",
        "prowler:entra_legacy_authentication_blocked",
        "scuba:MS.AAD.1.1v1",
    }
    text = (get_settings().catalog_dir / witnesses.FILE_NAME).read_text(encoding="utf-8")
    assert "checked 2026-12-13" in text


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"schema": "nope", "groups": []}, "schema"),
        ({"schema": witnesses.SCHEMA, "groups": []}, "No witness groups"),
        (
            {
                "schema": witnesses.SCHEMA,
                "groups": [{"key": "a1", "title": "A", "checks": ["maester:MT.1", "maester:MT.2"]}],
            },
            "two tools",
        ),
        (
            {
                "schema": witnesses.SCHEMA,
                "groups": [{"key": "a1", "title": "A", "checks": ["maester:MT.1", "evil:x"]}],
            },
            "bad check",
        ),
        (
            {
                "schema": witnesses.SCHEMA,
                "groups": [
                    {"key": "a1", "title": "A", "checks": ["maester:MT.1", "prowler:x"]},
                    {"key": "b1", "title": "B", "checks": ["maester:MT.1", "scuba:Y"]},
                ],
            },
            "belongs to one group",
        ),
        (
            {
                "schema": witnesses.SCHEMA,
                "groups": [{"key": "a1", "title": "A", "checks": ["maester:MT.1", "prowler:x"]}],
                "not_equivalent": [{"checks": ["maester:MT.1", "prowler:x"], "why": "w"}],
            },
            "not equivalent",
        ),
    ],
)
def test_witness_file_refusals(data: dict[str, object], message: str) -> None:
    with pytest.raises(witnesses.WitnessFileError, match=message):
        witnesses.parse(data)


def test_missing_file_means_no_groups(tmp_path: Path) -> None:
    assert witnesses.load(tmp_path).groups == ()
