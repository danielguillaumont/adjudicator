"""Access review rules (docs/review-rules.md) against the fixture story. Pure: no database."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_identity import generator, raw_snapshot

from adjudicator.access_review import (
    GLOBAL_ADMIN_KEY,
    ITEM_GROUPS,
    CompletedReview,
    Context,
    GrantFacts,
    PrincipalFacts,
    ReviewedItem,
    Scope,
    coverage_of,
    global_admin_count,
    item_group,
    justification_problem,
    recommend,
    state_hash,
)
from adjudicator.identity import normalise
from adjudicator.redaction import token

ROOT = Path(__file__).resolve().parents[3]
STORY = json.loads((ROOT / "fixtures/harbourline-identity/story.json").read_text(encoding="utf-8"))
SALT = "rules-salt"


def grant_facts(day: int) -> tuple[list[GrantFacts], datetime, dict[str, Any]]:
    n = normalise(raw_snapshot(day), SALT)
    principals = {p.object_id: p for p in n.principals}
    resources = {r.resource_key: r for r in n.resources}
    out = []
    for g in n.grants:
        p, r = principals[g.principal_object_id], resources[g.resource_key]
        person = p.kind in ("member", "guest")
        out.append(
            GrantFacts(
                fingerprint=g.fingerprint,
                principal=PrincipalFacts(
                    object_id=p.object_id,
                    key=token("id", p.object_id, SALT),
                    label=p.upn_redacted if person and p.upn_redacted else p.display_name_redacted,
                    kind=p.kind,
                    enabled=p.enabled,
                    last_sign_in=p.last_sign_in,
                    sign_in_unknown_reason=p.sign_in_unknown_reason,
                    home_domain=p.home_domain,
                    attributes=p.attributes,
                ),
                resource_key=r.resource_key,
                resource_name=r.display_name,
                resource_kind=r.kind,
                privileged=r.privileged,
                assignment_type=g.assignment_type,
                scope=g.scope,
                attributes=g.attributes,
            )
        )
    return out, n.taken_at, principals


def upn(name: str) -> str:
    return token("user", name, SALT)


def context(grants: list[GrantFacts], taken_at: datetime, **overrides: Any) -> Context:
    breakglass = {
        g.principal.object_id
        for g in grants
        if g.principal.label in {upn(u) for u in STORY["breakGlass"]}
    }
    base = Context(
        taken_at=taken_at,
        partner_domains=frozenset(STORY["partnerDomains"]),
        break_glass=frozenset(breakglass),
        global_admin_count=global_admin_count(grants),
    )
    return replace(base, **overrides)


def flagged(grants: list[GrantFacts], ctx: Context, code: str) -> list[GrantFacts]:
    return [g for g in grants if any(r.code == code for r in recommend(g, ctx))]


@pytest.fixture(scope="module")
def day88() -> tuple[list[GrantFacts], datetime]:
    grants, taken, _ = grant_facts(88)
    return grants, taken


@pytest.fixture(scope="module")
def day45() -> tuple[list[GrantFacts], datetime]:
    grants, taken, _ = grant_facts(45)
    return grants, taken


# --------------------------------------------------------------- every rule


def test_disabled_account_still_holding_a_role(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    hits = flagged(grants, context(grants, taken), "disabled_role_holder")
    assert len(hits) == 1
    assert hits[0].resource_key == GLOBAL_ADMIN_KEY
    assert hits[0].principal.object_id == generator().oid("user:former-it")
    rec = next(
        r for r in recommend(hits[0], context(grants, taken)) if r.code == "disabled_role_holder"
    )
    assert rec.message == "This account is disabled but still holds Global Administrator."
    assert rec.suggestion == "revoke"
    # A disabled account's group membership isn't a role: not this rule.
    members = [g for g in grants if g.principal.enabled is False and not g.is_role]
    assert members and not flagged(members, context(grants, taken), "disabled_role_holder")


def test_guests_with_no_sign_in_for_90_days(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    hits = flagged(grants, context(grants, taken), "guest_inactive")
    guests = {g.principal.object_id for g in hits}
    assert len(guests) == 3
    for g in hits:
        assert g.principal.kind == "guest" and g.principal.last_sign_in is not None
        assert (taken - g.principal.last_sign_in).days >= 90
    message = next(
        r.message for r in recommend(hits[0], context(grants, taken)) if r.code == "guest_inactive"
    )
    assert message.startswith("This guest hasn't signed in for ") and " days (last on " in message


def test_unknown_sign_in_is_never_called_inactive(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    guest = next(g for g in grants if g.principal.kind == "guest")
    unknown = replace(
        guest,
        principal=replace(
            guest.principal,
            last_sign_in=None,
            sign_in_unknown_reason="Sign-in activity needs a Microsoft Entra ID P1 or P2 licence.",
        ),
    )
    assert not flagged([unknown], context(grants, taken), "guest_inactive")
    none_recorded = [
        g for g in grants if g.principal.sign_in_unknown_reason and g.principal.kind == "guest"
    ]
    assert none_recorded and not flagged(none_recorded, context(grants, taken), "guest_inactive")


def test_global_admin_count_above_the_limit(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    ctx = context(grants, taken)
    assert ctx.global_admin_count == 7
    hits = flagged(grants, ctx, "global_admin_count")
    assert len(hits) == 7 and {g.resource_key for g in hits} == {GLOBAL_ADMIN_KEY}
    assert recommend(hits[0], ctx)[-1].message.startswith("7 accounts hold Global Administrator")
    assert not flagged(grants, replace(ctx, global_admin_limit=7), "global_admin_count")


def test_standing_admin_only_when_pim_is_possible(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    # The fictional tenant has P1 only: PIM isn't possible, so no recommendation.
    assert not flagged(grants, context(grants, taken), "standing_admin")
    hits = flagged(grants, context(grants, taken, pim_available=True), "standing_admin")
    assert hits
    for g in hits:
        assert g.is_role and g.privileged and g.assignment_type == "active"
        assert g.principal.kind == "member"
    ctx = context(grants, taken, pim_available=True)
    # Break-glass accounts are permanent by design.
    assert not any(g.principal.object_id in ctx.break_glass for g in hits)


def test_high_privilege_app_with_no_owner(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    hits = flagged(grants, context(grants, taken), "app_privileged_no_owner")
    assert sorted(g.resource_name for g in hits) == [
        "Microsoft Graph: Directory.ReadWrite.All",
        "Microsoft Graph: Sites.FullControl.All",
    ]
    assert {g.principal.label for g in hits} == {"Legacy backup agent"}


def test_credential_expiring_within_30_days(
    day88: tuple[list[GrantFacts], datetime], day45: tuple[list[GrantFacts], datetime]
) -> None:
    grants, taken = day88
    hits = flagged(grants, context(grants, taken), "credential_expiring")
    assert {g.principal.label for g in hits} == {"Payroll export (fictional)"}
    rec = next(
        r for r in recommend(hits[0], context(grants, taken)) if r.code == "credential_expiring"
    )
    assert (
        rec.message
        == "A credential of Payroll export (fictional) expires on 6 Dec 2026, within 30 days."
    )
    # On day 45 it was still 52 days away.
    early, when = day45
    assert not flagged(early, context(early, when), "credential_expiring")


def test_guest_from_an_unrecognised_domain(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    hits = flagged(grants, context(grants, taken), "guest_unrecognised_domain")
    assert {g.principal.home_domain for g in hits} == {"oldvendor-imaging.example"}
    # With no partner list set, the rule can't judge and stays quiet.
    assert not flagged(
        grants, context(grants, taken, partner_domains=frozenset()), "guest_unrecognised_domain"
    )
    # Subdomains of a partner count as the partner.
    guest = hits[0]
    sub = replace(
        guest, principal=replace(guest.principal, home_domain="eu.brightsmile-lab.example")
    )
    assert not flagged([sub], context(grants, taken), "guest_unrecognised_domain")


def test_break_glass_accounts_are_marked_keep(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    hits = flagged(grants, context(grants, taken), "break_glass")
    assert hits
    assert all(
        next(r for r in recommend(g, context(grants, taken)) if r.code == "break_glass").suggestion
        == "keep"
        for g in hits
    )


def test_every_rule_is_documented() -> None:
    doc = (ROOT / "docs/review-rules.md").read_text(encoding="utf-8")
    for code in (
        "disabled_role_holder",
        "guest_inactive",
        "global_admin_count",
        "standing_admin",
        "app_privileged_no_owner",
        "credential_expiring",
        "guest_unrecognised_domain",
        "break_glass",
    ):
        assert f"`{code}`" in doc, code


def test_every_message_is_one_sentence(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, taken = day88
    ctx = context(grants, taken, pim_available=True)
    messages = {r.message for g in grants for r in recommend(g, ctx)}
    assert len({m.split(" ")[0] for m in messages}) >= 6
    for message in messages:
        assert message.endswith(".") and message.count(". ") == 0, message


# -------------------------------------------------------------------- scope


def test_item_groups_follow_the_scope(day88: tuple[list[GrantFacts], datetime]) -> None:
    grants, _ = day88
    everything = Counter(item_group(g, Scope.everything()) for g in grants)
    assert None not in everything
    assert set(everything) == set(ITEM_GROUPS)
    roles_only = [
        g for g in grants if item_group(g, Scope(frozenset({"privileged_roles"}))) is not None
    ]
    assert all(g.is_role and g.privileged for g in roles_only)
    # A guest's group membership: reviewed as a guest when guests are in scope...
    guest_member = next(
        g for g in grants if g.principal.kind == "guest" and g.assignment_type == "member"
    )
    assert item_group(guest_member, Scope(frozenset({"guests", "groups"}))) == "guests"
    # ...otherwise as a member of a chosen group, and only that group.
    chosen = Scope(frozenset({"groups"}), frozenset({guest_member.resource_key}))
    assert item_group(guest_member, chosen) == "groups"
    assert (
        item_group(guest_member, Scope(frozenset({"groups"}), frozenset({"group:other"}))) is None
    )


def test_justification_rules() -> None:
    assert (
        justification_problem("revoke", False, "")
        == "A justification is required for every revocation."
    )
    assert (
        justification_problem("keep", True, " ")
        == "A justification is required for keeping privileged access."
    )
    assert justification_problem("keep", False, None) is None
    assert justification_problem("needs_info", True, None) is None
    assert justification_problem("delete", False, "x") is not None


# ----------------------------------------------------------------- coverage


def test_the_day_70_global_admin_is_unreviewed_after_the_day_45_review(
    day45: tuple[list[GrantFacts], datetime], day88: tuple[list[GrantFacts], datetime]
) -> None:
    before, taken45 = day45
    after, _ = day88
    scope = Scope(frozenset({"privileged_roles"}))
    completed = taken45 + timedelta(days=5)
    review = CompletedReview(
        "c1",
        "Autumn",
        completed,
        scope,
        {
            g.fingerprint: ReviewedItem(g.fingerprint, state_hash(g), completed, "keep")
            for g in before
            if item_group(g, scope)
        },
    )
    rows = {g.fingerprint: (g, coverage_of(g, [review])) for g in after}
    new_admins = [
        (g, row)
        for g, row in rows.values()
        if g.resource_key == GLOBAL_ADMIN_KEY and row.status == "unreviewed"
    ]
    assert len(new_admins) == 1
    assert new_admins[0][1].reason == "Appeared after the access review completed on 20 Oct 2026."
    others = [
        row
        for g, row in rows.values()
        if g.resource_key == GLOBAL_ADMIN_KEY and row.status != "unreviewed"
    ]
    assert len(others) == 6 and {r.status for r in others} == {"current"}
    # A grant outside the review's scope was never covered.
    member = next(g for g, _ in rows.values() if g.assignment_type == "member")
    assert coverage_of(member, [review]).reason == "No completed access review covers it yet."


def test_a_reviewed_grant_whose_account_was_disabled_is_stale(
    day45: tuple[list[GrantFacts], datetime], day88: tuple[list[GrantFacts], datetime]
) -> None:
    before, taken45 = day45
    after, _ = day88
    scope = Scope.everything()
    review = CompletedReview(
        "c1",
        "Everything",
        taken45,
        scope,
        {
            g.fingerprint: ReviewedItem(g.fingerprint, state_hash(g), taken45, "keep")
            for g in before
        },
    )
    stale = [(g, coverage_of(g, [review])) for g in after]
    stale = [(g, r) for g, r in stale if r.status == "stale"]
    # The receptionist who left on day 80 kept three group memberships.
    assert len(stale) == 3
    assert {g.principal.object_id for g, _ in stale} == {stale[0][0].principal.object_id}
    assert all(r.reason.endswith("(the account is now disabled).") for _, r in stale)


def test_the_newest_covering_review_decides() -> None:
    p = PrincipalFacts("o1", "id-1", "user-1", "member", enabled=True)
    grant = GrantFacts("fp", p, "role:x", "Role", "directory_role", True, "active")
    t = datetime(2026, 10, 1, tzinfo=UTC)
    narrow = CompletedReview(
        "new", "Guests", t + timedelta(days=10), Scope(frozenset({"guests"})), {}
    )
    broad = CompletedReview(
        "old",
        "All",
        t,
        Scope.everything(),
        {"fp": ReviewedItem("fp", state_hash(grant), t, "keep")},
    )
    row = coverage_of(grant, [narrow, broad])
    assert row.status == "current" and row.campaign_id == "old"
