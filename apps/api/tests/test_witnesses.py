"""Witness agreement (v2 M5): the Conflicting status, witness groups and the report."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from adjudicator import demo, witnesses
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.database import get_session_factory
from adjudicator.frameworks import sync_catalogs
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


# ------------------------------------------------------------------ with the demo


@pytest.fixture
def demo_tenants(engine: object, data_dir: Path) -> None:
    with get_session_factory()() as session:
        sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
        demo.seed(session, data_dir)
        demo.seed_tcm(session, data_dir)
        demo.seed_portfolio(session, data_dir)


def _tenant_id(client: object, name: str) -> str:
    tenants = client.get("/api/tenants").json()  # type: ignore[attr-defined]
    return next(t["id"] for t in tenants if t["displayName"].startswith(name))


def test_docket_shows_witnesses_and_the_conflict(demo_tenants: None, client: object) -> None:
    ostrander = _tenant_id(client, "Ostrander")
    body = client.get(  # type: ignore[attr-defined]
        "/api/dockets/cis-m365/controls/5.2.2.1",
        params={"tenantId": ostrander, "at": "2026-11-29T23:59:59Z"},
    ).json()
    assert body["status"]["status"] == "conflicting"
    tools = {w["tool"]: w for w in body["witnesses"]}
    assert set(tools) == {"maester", "prowler"}
    maester = next(c for c in tools["maester"]["checks"] if c["checkRef"] == "maester:MT.1006")
    assert not maester["mapped"]
    assert maester["outcome"] == "pass" and maester["fresh"] and maester["group"] == "mfa-admins"
    assert tools["prowler"]["checks"][0]["mapped"]
    (d,) = body["disagreements"]
    assert d["group"] == "mfa-admins"
    assert [c["checkRef"] for c in d["failing"]] == ["prowler:entra_admin_users_mfa_enabled"]
    assert [c["checkRef"] for c in d["passing"]] == ["maester:MT.1006"]
    # A week earlier, before the drift, the two sources agree.
    before = client.get(  # type: ignore[attr-defined]
        "/api/dockets/cis-m365/controls/5.2.2.1",
        params={"tenantId": ostrander, "at": "2026-11-20T23:59:59Z"},
    ).json()
    assert before["status"]["status"] == "partial" and before["disagreements"] == []


def test_harbourline_failure_names_the_disagreement(demo_tenants: None, client: object) -> None:
    harbourline = _tenant_id(client, "Harbourline")
    body = client.get(  # type: ignore[attr-defined]
        "/api/dockets/nist-csf-2/controls/PR.AA-03",
        params={"tenantId": harbourline, "at": "2026-10-22T23:59:59Z"},
    ).json()
    # MT.1033 failed too, with nothing contradicting it: Failing, with the disagreement named.
    assert body["status"]["status"] == "failing"
    assert any("Legacy authentication is blocked" in r for r in body["status"]["reasons"])
    assert [d["group"] for d in body["disagreements"]] == ["legacy-auth-blocked"]


def test_timeline_marks_conflicting_days(demo_tenants: None, client: object) -> None:
    ostrander = _tenant_id(client, "Ostrander")
    body = client.get(  # type: ignore[attr-defined]
        "/api/dockets/cis-m365/controls/5.2.2.1/timeline",
        params={"tenantId": ostrander, "from": "2026-11-01", "to": "2026-11-29"},
    ).json()
    by_day = {d["day"]: d["status"] for d in body["days"]}
    assert by_day["2026-11-29"] == "conflicting"
    assert by_day["2026-11-20"] in {"satisfied", "unknown"}
    assert body["coverage"]["counts"]["conflicting"] >= 1


def test_disagreement_report_screen_and_csv(demo_tenants: None, client: object) -> None:
    at = {"at": "2026-11-29T23:59:59Z"}
    body = client.get("/api/witnesses/disagreements", params=at).json()  # type: ignore[attr-defined]
    assert body["groups"] == 3
    rows = [(r["tenant"]["displayName"].split()[0], r["group"]) for r in body["rows"]]
    assert ("Ostrander", "mfa-admins") in rows
    csv_response = client.get(  # type: ignore[attr-defined]
        "/api/witnesses/disagreements", params={**at, "format": "csv"}
    )
    assert csv_response.headers["content-type"].startswith("text/csv")
    lines = csv_response.text.strip().splitlines()
    assert lines[0] == "tenant,witness_group,setting,side,tool,check,outcome,executed_at,run_id"
    assert any(",mfa-admins," in line and ",failed,Prowler," in line for line in lines[1:])
    assert "@" not in csv_response.text
    other = _tenant_id(client, "Larchmont")
    assert (
        client.get(  # type: ignore[attr-defined]
            "/api/witnesses/disagreements", params={**at, "tenantId": other}
        ).json()["rows"]
        == []
    )


def test_csv_neutralises_formulas() -> None:
    from adjudicator.witness_report import _safe

    assert _safe("=HYPERLINK()") == "'=HYPERLINK()"
    assert _safe("Harbourline") == "Harbourline"
