"""Risk-ranked reviews (v4 M4): every rule, the levels and the queue order."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from adjudicator import risk
from adjudicator.access_review import Context, GrantFacts, PrincipalFacts

T = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)
GA = "role:62e90394-69f5-4237-9190-012177145e10"


def person(kind: str = "member", **kw: object) -> PrincipalFacts:
    defaults: dict[str, object] = {"enabled": True, "last_sign_in": T - timedelta(days=2)}
    defaults.update(kw)
    return PrincipalFacts("o1", "id-1", "label", kind, **defaults)  # type: ignore[arg-type]


def grant(
    p: PrincipalFacts,
    key: str = "group:g1",
    name: str = "Sales",
    kind: str = "group",
    privileged: bool = False,
    assignment: str = "member",
    scope: str = "/",
) -> GrantFacts:
    return GrantFacts("fp", p, key, name, kind, privileged, assignment, scope=scope)


def ctx(**kw: object) -> Context:
    return Context(taken_at=T, **kw)  # type: ignore[arg-type]


def codes(r: risk.Risk) -> list[str]:
    return [reason.code for reason in r.reasons]


def test_an_ordinary_membership_is_routine_with_no_reasons() -> None:
    r = risk.assess(grant(person()), ctx(), [])
    assert (r.level, r.points, r.reasons) == ("routine", 0, ())


def test_a_tier0_role_is_high_with_standing_access() -> None:
    g = grant(person(), GA, "Global Administrator", "directory_role", True, "active")
    r = risk.assess(g, ctx(tier0_routes={GA: "x"}), ["standing_admin"])
    assert codes(r) == ["tier0_role", "standing_admin"] and r.points == 7 and r.level == "high"


def test_a_tier0_role_scoped_to_an_admin_unit_is_only_privileged() -> None:
    g = grant(person(), GA, "Global Administrator", "directory_role", True, "active", "/au/1")
    r = risk.assess(g, ctx(tier0_routes={GA: "x"}), [])
    assert codes(r) == ["privileged"] and r.level == "routine"


def test_a_group_on_a_tier0_path_is_elevated() -> None:
    r = risk.assess(grant(person()), ctx(tier0_routes={"group:g1": "route"}), [])
    assert codes(r) == ["tier0_path"] and r.level == "elevated"


@pytest.mark.parametrize(
    ("principal", "recs", "expected"),
    [
        (person(enabled=False), [], ["disabled"]),
        (person("guest"), [], ["guest"]),
        (person("guest"), ["guest_inactive"], ["guest", "guest_inactive"]),
        (person("guest"), ["guest_unrecognised_domain"], ["guest", "guest_unrecognised_domain"]),
        (person(last_sign_in=T - timedelta(days=120)), [], ["member_inactive"]),
        (person(last_sign_in=T - timedelta(days=89)), [], []),
        (person(), ["sod_conflict"], ["sod_conflict"]),
        (person("service_principal"), ["app_privileged_no_owner"], ["app_privileged_no_owner"]),
        (person("service_principal"), ["credential_expiring"], ["credential_expiring"]),
    ],
)
def test_each_rule(principal: PrincipalFacts, recs: list[str], expected: list[str]) -> None:
    r = risk.assess(grant(principal), ctx(), recs)
    assert codes(r) == expected
    assert r.points == sum(risk.POINTS[c] for c in expected)


def test_unknown_sign_in_is_never_counted_as_inactive() -> None:
    p = person(last_sign_in=None, sign_in_unknown_reason="licence")
    r = risk.assess(grant(p), ctx(), [])
    assert r.points == 0 and codes(r) == ["sign_in_unknown"]


def test_a_disabled_member_isnt_also_counted_inactive() -> None:
    p = person(enabled=False, last_sign_in=T - timedelta(days=400))
    assert codes(risk.assess(grant(p), ctx(), [])) == ["disabled"]


def test_break_glass_stays_routine_but_says_why() -> None:
    g = grant(person(), GA, "Global Administrator", "directory_role", True, "active")
    r = risk.assess(g, ctx(tier0_routes={GA: "x"}, break_glass=frozenset({"o1"})), [])
    assert r.level == "routine" and r.points == 5 and codes(r)[-1] == "break_glass"


def test_levels_and_order() -> None:
    assert [risk.level_for(n) for n in (0, 2, 3, 5, 6, 12)] == [
        "routine",
        "routine",
        "elevated",
        "elevated",
        "high",
        "high",
    ]
    a = risk.Risk("high", 6, ())
    b = risk.Risk("high", 9, ())
    c = risk.Risk("elevated", 5, ())
    assert sorted([c, a, b], key=risk.rank_key) == [b, a, c]


def test_sheet_text() -> None:
    g = grant(person(enabled=False))
    stored = risk.assess(g, ctx(), ["sod_conflict"]).to_json()
    assert risk.sheet_text(stored) == (
        "High (6): The account is disabled but still holds this; "
        "Part of a separation-of-duties conflict"
    )
    assert risk.sheet_text(None) == ""
