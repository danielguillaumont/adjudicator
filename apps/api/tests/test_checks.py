"""Custom checks as data (v5 M0): operators, unknowns, rules, loading, runs and mappings."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.catalogs import load_bundle
from adjudicator.checks import (
    Check,
    CheckProblem,
    Condition,
    check_cases,
    evaluate,
    load_checks,
    parse_checks,
    run_document,
)
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.parsers import detect_tool, parse_for_tool

ROOT = Path(__file__).resolve().parents[3]
BUILT_IN = ROOT / "catalogs" / "checks"


def check(**kw: object) -> Check:
    base: dict[str, object] = {"id": "CHK-T-01", "title": "t", "why": "w", "target": "grants"}
    base.update(kw)
    return Check(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("op", "actual", "value", "expected"),
    [
        ("equals", "Guest", "guest", True),
        ("not_equals", "a", "b", True),
        ("in", "Member", ["member", "guest"], True),
        ("not_in", "x", ["a"], True),
        ("contains", ["Global Administrator"], "global administrator", True),
        ("contains", "Payments - submit", "submit", True),
        ("not_contains", [], "x", True),
        ("matches", "svc-backup", "svc-*", True),
        ("at_least", 3, 2, True),
        ("at_most", 3, 2, False),
        ("at_least", "3", 2, False),  # not a number: false, never an error
        ("is_true", True, None, True),
        ("is_false", True, None, False),
    ],
)
def test_operators(op: str, actual: object, value: object, expected: bool) -> None:
    assert Condition("f", op, value).evaluate({"f": actual}) is expected


def test_missing_fields_are_unknown_never_false_or_true() -> None:
    assert Condition("f", "at_most", 89).evaluate({}) is None
    assert Condition("f", "exists").evaluate({}) is False
    assert Condition("f", "missing").evaluate({"f": None}) is True


def test_forbid_require_and_min_count() -> None:
    guest_role = [Condition("guest", "is_true"), Condition("kind", "equals", "role")]
    forbid = check(select=guest_role, forbid=True)
    assert evaluate(forbid, [{"guest": False, "kind": "role"}]).outcome == "pass"
    failed = evaluate(forbid, [{"label": "g1", "guest": True, "kind": "role"}])
    assert failed.outcome == "fail" and failed.failing == ("g1",)
    assert evaluate(forbid, [{"kind": "role"}]).outcome == "unknown"

    recent = check(
        select=[Condition("privileged", "is_true")], require=[Condition("days", "at_most", 89)]
    )
    rows = [
        {"label": "a", "privileged": True, "days": 3},
        {"label": "b", "privileged": True},  # sign-in unknown
    ]
    result = evaluate(recent, rows)
    assert result.outcome == "unknown" and result.unknown == ("b",)
    rows.append({"label": "c", "privileged": True, "days": 120})
    result = evaluate(recent, rows)
    assert result.outcome == "fail" and result.failing == ("c",)
    assert result.reason == "1 of 3 doesn't meet the rule."

    two = check(select=[Condition("bg", "is_true")], min_count=2)
    assert evaluate(two, [{"bg": True}, {"bg": True}]).outcome == "pass"
    assert evaluate(two, [{"bg": True}]).outcome == "fail"
    assert evaluate(two, [{"bg": True}, {}]).outcome == "unknown"


def test_built_in_checks_load_and_their_cases_hold() -> None:
    checks = load_checks([BUILT_IN])
    assert [c.id for c in checks] == [
        "CHK-AM-01",
        "CHK-CA-01",
        "CHK-CA-02",
        "CHK-ENTRA-01",
        "CHK-ENTRA-02",
        "CHK-ENTRA-03",
    ]
    assert check_cases(checks) == []
    assert all({c.expect for c in ch.cases} >= {"pass", "fail"} for ch in checks)


def test_a_wrong_case_is_reported() -> None:
    [wrong] = parse_checks(
        {
            "check": [
                {
                    "id": "CHK-T-01",
                    "title": "t",
                    "why": "w",
                    "target": "grants",
                    "select": [{"field": "guest", "op": "is_true"}],
                    "forbid": True,
                    "controls": {"nist-csf-2": ["PR.AA-05"]},
                    "case": [
                        {"name": "ok", "expect": "pass", "records": []},
                        {"name": "wrong", "expect": "fail", "records": [{"guest": False}]},
                    ],
                }
            ]
        },
        "t.toml",
    )
    assert check_cases([wrong]) == ["CHK-T-01: case 'wrong' gave pass, expected fail."]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"id": "bad"}, "should look like"),
        ({"target": "users"}, "target must be one of"),
        ({"forbid": False}, "say what must hold"),
        ({"min_count": 2}, "can't be combined"),
        ({"select": [{"field": "x", "op": "eval"}]}, "unknown op"),
        ({"select": [{"field": "__class__", "op": "exists"}]}, "isn't a field name"),
        ({"select": [{"field": "x", "op": "in", "value": "a"}]}, "needs a list value"),
        ({"controls": {}}, "at least one control"),
        ({"case": [{"expect": "pass", "records": []}]}, "one passing and one failing"),
    ],
)
def test_bad_checks_are_refused_with_a_reason(change: dict[str, object], message: str) -> None:
    item: dict[str, object] = {
        "id": "CHK-T-01",
        "title": "t",
        "why": "w",
        "target": "grants",
        "forbid": True,
        "controls": {"nist-csf-2": ["PR.AA-05"]},
        "case": [
            {"expect": "pass", "records": []},
            {"expect": "fail", "records": [{}]},
        ],
    }
    item.update(change)
    with pytest.raises(CheckProblem, match=message):
        parse_checks({"check": [item]}, "t.toml")


def test_built_in_checks_sync_as_curated_mappings() -> None:
    bundle = load_bundle(ROOT / "catalogs")
    rows = {
        (m.framework, r.check_ref, r.control_ref)
        for m in bundle.mapping_files
        for r in m.mappings
        if r.check_ref.startswith("custom:")
    }
    assert ("nist-csf-2", "custom:CHK-ENTRA-02", "PR.AA-05") in rows
    assert ("soc2-tsc-2017", "custom:CHK-ENTRA-02", "CC6.3") in rows


def test_run_document_parses_as_the_checks_tool() -> None:
    results = [evaluate(c, []) for c in load_checks([BUILT_IN])]
    document = run_document(
        results,
        executed_at=datetime(2026, 12, 1, tzinfo=UTC),
        tenant_guid="d5ffead2-0555-4abc-b5f0-734ccd124d13",
        tenant_name="Harbourline Dental Group (fictional)",
        tenant_domain="harbourline.example",
        snapshot_id="s",
    )
    data = json.dumps(document).encode()
    assert detect_tool(data) == "checks"
    run = parse_for_tool("checks", data)
    outcomes = {r.check_ref: r.outcome for r in run.results}
    # No break-glass records at all: fewer than two meet the rule, so it fails.
    assert outcomes == {
        "custom:CHK-AM-01": "pass",  # no SMS or voice record, so nothing is weak
        "custom:CHK-CA-01": "fail",  # no policy at all
        "custom:CHK-CA-02": "fail",
        "custom:CHK-ENTRA-01": "fail",
        "custom:CHK-ENTRA-02": "pass",
        "custom:CHK-ENTRA-03": "pass",
    }


def test_unknown_is_imported_as_skipped_never_pass() -> None:
    unknown = evaluate(check(select=[Condition("x", "is_true")], forbid=True), [{}])
    doc = run_document(
        [unknown],
        executed_at=datetime(2026, 12, 1, tzinfo=UTC),
        tenant_guid=None,
        tenant_name="t",
        tenant_domain=None,
        snapshot_id="s",
    )
    [row] = doc["results"]
    assert row["outcome"] == "skipped" and "never counted as passing" in row["details"]


def test_run_on_the_demo_imports_a_run_and_maps_the_tenants_own_checks(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main
    from adjudicator.models import CollectionRun, LedgerEntry, Mapping

    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_identity(session, data_dir)
    own = data_dir / "checks"
    own.mkdir(parents=True)
    (own / "ours.toml").write_text(
        """
[[check]]
id = "CHK-OURS-01"
title = "No disabled account holds anything privileged"
why = "Disabled accounts should be cleaned up."
target = "grants"
select = [
  { field = "resource.privileged", op = "is_true" },
  { field = "principal.enabled", op = "is_false" },
]
forbid = true
controls = { nist-csf-2 = ["PR.AA-05"] }
  [[check.case]]
  expect = "pass"
  records = []
  [[check.case]]
  expect = "fail"
  records = [{ "resource.privileged" = true, "principal.enabled" = false }]
""",
        encoding="utf-8",
    )
    assert main(["checks", "test"]) == 0
    assert main(["checks", "run", "--tenant", "harbourline.example"]) == 0
    out = capsys.readouterr().out
    assert "CHK-OURS-01" in out and "Mapped 1 of your own check(s)" in out
    run = session.scalars(select(CollectionRun).where(CollectionRun.tool == "checks")).one()
    assert len(run.results) == 7  # six built-in (CA and AM ones unknown: no snapshot) and ours
    mapping = session.scalars(
        select(Mapping).where(Mapping.check_ref == "custom:CHK-OURS-01")
    ).one()
    assert mapping.origin == "owner" and mapping.status == "approved"
    types = [e.entry_type for e in session.scalars(select(LedgerEntry))]
    assert "run.imported" in types and "mapping.decided" in types
    # Running again maps nothing new.
    assert main(["checks", "run", "--tenant", "harbourline.example"]) == 0
    assert "Mapped" not in capsys.readouterr().out
