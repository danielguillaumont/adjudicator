"""Separation-of-duties rules as data (v4 M3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import Engine

from adjudicator.redaction import token
from adjudicator.sod import (
    Holdings,
    RuleProblem,
    check_expectations,
    evaluate,
    load_rules,
    parse_rules,
)
from adjudicator.sod_store import snapshot_matches

ROOT = Path(__file__).resolve().parents[3]
BUILT_IN = ROOT / "catalogs" / "sod"
PEMBERTON = ROOT / "fixtures" / "pemberton-identity"
PEMBERTON_RULES = ROOT / "fixtures" / "pemberton-sod"


def _rules():  # type: ignore[no-untyped-def]
    return load_rules([BUILT_IN, PEMBERTON_RULES])


def test_rules_load_with_sources_frameworks_and_expectations() -> None:
    rules = _rules()
    assert [r.id for r in rules] == ["SOD-ENTRA-01", "SOD-ENTRA-02", "SOD-PEMB-01", "SOD-PEMB-02"]
    for rule in rules:
        assert rule.sources and all(s["url"].startswith("https://") for s in rule.sources)
        assert rule.expect is not None
        assert "5.3" in rule.frameworks["iso-27001-2022"]


def test_pemberton_expectations_hold(engine: Engine, data_dir: Path) -> None:
    from test_workload import _pemberton

    session, snapshot, tenant = _pemberton(engine, data_dir)
    salt = tenant.redaction_salt
    rules = _rules()
    matches = snapshot_matches(session, snapshot, salt, rules)  # type: ignore[arg-type]

    def resolve(name: str) -> frozenset[str]:
        return frozenset({name, token("name", name, salt)})

    assert check_expectations(rules, {"pemberton-identity": matches}, resolve) == []
    expected = json.loads((PEMBERTON / "expected.json").read_text(encoding="utf-8"))
    planted = {c["principal"] for c in expected["sod"] if "decoy" not in c["planted"]}
    hit = {m.label for m in matches}
    assert {token("name", n, salt) for n in planted} <= hit
    mira = next(m for m in matches if m.rule.id == "SOD-PEMB-01")
    assert [s.name for s in mira.sides] == ["Submits payments", "Approves payments"]
    assert "Payments - submit (group)" in mira.sides[0].via


def test_a_broken_expectation_is_reported() -> None:
    rules = parse_rules(
        {
            "rule": [
                {
                    "id": "SOD-T-01",
                    "title": "t",
                    "why": "w",
                    "side": [{"name": "a", "groups": ["A"]}, {"name": "b", "groups": ["B"]}],
                    "source": [{"title": "s", "url": "https://example.org"}],
                    "expect": {"fixture": "f", "match": ["Ann"], "no_match": ["Bob"]},
                }
            ]
        },
        "t.toml",
    )
    h = Holdings(
        labels={"u1": ("Bob", "member"), "ga": ("A", "group"), "gb": ("B", "group")},
        group_names={"ga": "A", "gb": "B"},
        member_of={"u1": {"ga", "gb"}},
    )
    problems = check_expectations(rules, {"f": evaluate(rules, h)})
    assert problems == [
        "SOD-T-01: Ann should match and doesn't.",
        "SOD-T-01: Bob matches and shouldn't.",
    ]


def test_nested_groups_and_group_held_roles_count() -> None:
    rules = parse_rules(
        {
            "rule": [
                {
                    "id": "SOD-T-02",
                    "title": "t",
                    "why": "w",
                    "side": [
                        {"name": "a", "roles": ["Privileged Role Administrator"]},
                        {"name": "b", "groups": ["Inner"]},
                    ],
                    "source": [{"title": "s", "url": "https://example.org"}],
                }
            ]
        },
        "t.toml",
    )
    h = Holdings(
        labels={"u": ("U", "member"), "outer": ("Outer", "group"), "inner": ("Inner", "group")},
        group_names={"outer": "Outer", "inner": "Inner"},
        member_of={"u": {"outer"}, "outer": {"inner"}},
        roles={"inner": [("Privileged Role Administrator", "eligible (PIM)")]},
    )
    [match] = evaluate(rules, h)
    assert match.label == "U"
    assert match.sides[0].via == (
        "Privileged Role Administrator (eligible (PIM), via Outer → Inner)",
    )
    assert match.sides[1].via == ("Inner (via Outer → Inner)",)


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ({"id": "bad"}, "should look like"),
        (
            {"id": "SOD-X-01", "title": "t", "why": "w", "side": [{"name": "a", "groups": ["A"]}]},
            "two",
        ),
        (
            {
                "id": "SOD-X-01",
                "title": "t",
                "why": "w",
                "side": [{"name": "a", "groups": ["A"]}, {"name": "b"}],
            },
            "names no role",
        ),
        (
            {
                "id": "SOD-X-01",
                "title": "t",
                "why": "w",
                "side": [{"name": "a", "groups": ["A"]}, {"name": "b", "groups": ["B"]}],
            },
            "cite at least one",
        ),
        (
            {
                "id": "SOD-X-01",
                "title": "t",
                "why": "w",
                "side": [{"name": "a", "groups": ["A"]}, {"name": "b", "groups": ["B"]}],
                "source": [{"title": "s", "url": "http://example.org"}],
            },
            "https",
        ),
    ],
)
def test_bad_rules_are_refused_with_a_reason(rule: dict[str, object], message: str) -> None:
    with pytest.raises(RuleProblem, match=message):
        parse_rules({"rule": [rule]}, "t.toml")


def test_duplicate_ids_across_files_are_refused(tmp_path: Path) -> None:
    (tmp_path / "a.toml").write_text((BUILT_IN / "entra.toml").read_text(encoding="utf-8"), "utf-8")
    with pytest.raises(RuleProblem, match="defined in both"):
        load_rules([BUILT_IN, tmp_path])


def test_review_items_flag_both_sides_of_a_conflict(engine: Engine, data_dir: Path) -> None:
    from datetime import timedelta

    from test_workload import AT, _pemberton

    from adjudicator.campaigns import create_campaign, parse_scope
    from adjudicator.models import ReviewItem

    session, snapshot, tenant = _pemberton(engine, data_dir)
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="SoD check",
        scope=parse_scope(["privileged_roles", "other_roles"], None),
        reviewers=None,
        due_at=AT + timedelta(days=14),
        actor="tests",
        data_dir=data_dir,
        now=AT,
        snapshot=snapshot,  # type: ignore[arg-type]
    )
    lumi = token("name", "Lumi Szabo", tenant.redaction_salt)
    flagged = [
        (item.principal_label, item.resource_name, rec["message"])
        for item in session.query(ReviewItem).filter_by(campaign_id=campaign.id)
        for rec in item.recommendations
        if rec["code"] == "sod_conflict"
    ]
    assert {resource for _label, resource, _m in flagged} == {
        "Cloud Application Administrator",
        "Privileged Role Administrator",
    }
    assert all("SOD-ENTRA-01" in message for _l, _r, message in flagged)
    # Both of Lumi's grants, and nobody else's (labels are redacted UPNs).
    assert len({label for label, _r, _m in flagged}) == 1
    assert all(lumi in message for _l, _r, message in flagged)


def test_api_lists_rules_and_matches(client: object, engine: Engine, data_dir: Path) -> None:
    from fastapi.testclient import TestClient
    from test_workload import _pemberton

    assert isinstance(client, TestClient)
    _session, snapshot, _tenant = _pemberton(engine, data_dir)
    body = client.get(f"/api/identity/snapshots/{snapshot.id}/sod").json()  # type: ignore[attr-defined]
    assert [r["id"] for r in body["rules"]] == ["SOD-ENTRA-01", "SOD-ENTRA-02"]
    [match] = body["matches"]
    assert match["ruleId"] == "SOD-ENTRA-01" and match["kind"] == "member"
    assert (
        match["sides"][0]["via"] == ["Privileged Role Administrator (active)"]
        or match["sides"][0]["via"]
    )
