"""Risk-ranked reviews (v4 M4): a deterministic, explained risk level per grant.

Pure. Each rule adds named points; the total sets a level (High, Elevated,
Routine) that orders the reviewer's queue. The points are a sort key with
reasons, not a probability or a percentage of anything. The table is in
docs/risk.md and ADR 0032; every rule is unit-tested.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from adjudicator.access_review import Context, GrantFacts

Level = Literal["high", "elevated", "routine"]
LEVELS: Final[tuple[Level, ...]] = ("high", "elevated", "routine")
LEVEL_LABELS: Final[dict[Level, str]] = {
    "high": "High",
    "elevated": "Elevated",
    "routine": "Routine",
}
HIGH_AT: Final = 6
ELEVATED_AT: Final = 3
MEMBER_INACTIVE_DAYS: Final = 90

# Points per rule. Changing one is a documented decision (docs/risk.md).
POINTS: Final[dict[str, int]] = {
    "tier0_role": 5,
    "tier0_path": 4,
    "privileged": 2,
    "standing_admin": 2,
    "disabled": 3,
    "guest": 1,
    "guest_inactive": 3,
    "member_inactive": 3,
    "guest_unrecognised_domain": 2,
    "app_privileged_no_owner": 2,
    "credential_expiring": 1,
    "sod_conflict": 3,
}


@dataclass(frozen=True)
class Reason:
    code: str
    points: int
    text: str


@dataclass(frozen=True)
class Risk:
    level: Level
    points: int
    reasons: tuple[Reason, ...]

    def to_json(self) -> dict[str, object]:
        return {
            "level": self.level,
            "points": self.points,
            "reasons": [{"code": r.code, "points": r.points, "text": r.text} for r in self.reasons],
        }


def level_for(points: int) -> Level:
    if points >= HIGH_AT:
        return "high"
    if points >= ELEVATED_AT:
        return "elevated"
    return "routine"


def assess(grant: GrantFacts, ctx: Context, recommendation_codes: Sequence[str]) -> Risk:
    """Risk for one grant, from the facts and the recommendations already computed."""
    p = grant.principal
    codes = set(recommendation_codes)
    reasons: list[Reason] = []

    def add(code: str, text: str) -> None:
        reasons.append(Reason(code, POINTS[code], text))

    route = ctx.tier0_routes.get(grant.resource_key)
    tier0_role = bool(route) and grant.is_role and grant.scope == "/"
    if tier0_role:
        add("tier0_role", f"{grant.resource_name} is a tier-0 role.")
    elif route and not grant.is_role:
        add("tier0_path", "Leads to a tier-0 role or permission.")
    if grant.privileged and not tier0_role and not (route and not grant.is_role):
        add("privileged", f"{grant.resource_name} is privileged.")
    if "standing_admin" in codes:
        add("standing_admin", "Permanent assignment that could be eligible through PIM.")
    if p.enabled is False:
        add("disabled", "The account is disabled but still holds this.")
    if p.kind == "guest":
        add("guest", "Guest account.")
    if "guest_inactive" in codes:
        add("guest_inactive", "Guest hasn't signed in for 90 days or more.")
    elif p.kind == "member" and p.last_sign_in is not None and p.enabled is not False:
        idle = (ctx.taken_at - p.last_sign_in).days
        if idle >= MEMBER_INACTIVE_DAYS:
            add("member_inactive", f"No sign-in for {idle} days.")
    for code, text in (
        ("guest_unrecognised_domain", "Guest from a domain that isn't a recognised partner."),
        ("app_privileged_no_owner", "Privileged app with no owner."),
        ("credential_expiring", "App credential expires within 30 days."),
        ("sod_conflict", "Part of a separation-of-duties conflict."),
    ):
        if code in codes:
            add(code, text)

    points = sum(r.points for r in reasons)
    level = level_for(points)
    notes: list[Reason] = []
    if p.object_id in ctx.break_glass:
        # Break-glass accounts hold Global Administrator by design: keep them out of
        # the top of the queue, but say why.
        level = "routine"
        notes.append(Reason("break_glass", 0, "Break-glass account: held by design."))
    if p.last_sign_in is None and p.kind in ("member", "guest") and p.sign_in_unknown_reason:
        notes.append(Reason("sign_in_unknown", 0, "Sign-in activity unknown, so not counted."))
    return Risk(level, points, tuple(reasons + notes))


def rank_key(risk: Risk) -> tuple[int, int]:
    """Sort key: level first, then points (highest first)."""
    return (LEVELS.index(risk.level), -risk.points)


def sheet_text(stored: object) -> str:
    """ "High (8): tier-0 role; permanent assignment" for a reviewer sheet cell."""
    if not isinstance(stored, dict) or stored.get("level") not in LEVEL_LABELS:
        return ""  # items frozen before v4 M4 have no risk
    reasons = [str(r["text"]).rstrip(".") for r in stored.get("reasons") or [] if r.get("points")]
    label = f"{LEVEL_LABELS[stored['level']]} ({stored.get('points', 0)})"
    return f"{label}: {'; '.join(reasons)}" if reasons else label
