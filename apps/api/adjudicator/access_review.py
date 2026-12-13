"""Access reviews (Excommunicado): scope, recommendations and coverage. Pure.

No FastAPI and no database: the store layer builds these dataclasses from a
snapshot, and everything here is a function of them. The rules are documented
in ``docs/review-rules.md``; each one explains itself in one sentence.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal

from adjudicator.identity import GLOBAL_ADMIN_TEMPLATE
from adjudicator.reviews import ReviewedSnapshot, review_state

ItemGroup = Literal["privileged_roles", "other_roles", "guests", "app_permissions", "groups"]
Suggestion = Literal["revoke", "review", "keep"]
Coverage = Literal["unreviewed", "current", "stale"]

ITEM_GROUPS: Final[tuple[ItemGroup, ...]] = (
    "privileged_roles",
    "other_roles",
    "guests",
    "app_permissions",
    "groups",
)
GROUP_LABELS: Final[dict[str, str]] = {
    "privileged_roles": "Privileged roles",
    "other_roles": "Other directory roles",
    "guests": "Guests",
    "app_permissions": "App permissions",
    "groups": "Group memberships",
}
DEFAULT_REVIEWERS: Final[dict[str, str]] = {
    "privileged_roles": "IT lead",
    "other_roles": "IT lead",
    "guests": "Practice manager",
    "app_permissions": "App owner",
    "groups": "Group owner",
}
ROLE_TYPES: Final = frozenset({"active", "eligible"})
APP_TYPES: Final = frozenset({"app_permission", "delegated_grant"})
GUEST_INACTIVE_DAYS: Final = 90
CREDENTIAL_WARNING_DAYS: Final = 30
DEFAULT_GLOBAL_ADMIN_LIMIT: Final = 4
GLOBAL_ADMIN_KEY: Final = f"role:{GLOBAL_ADMIN_TEMPLATE}"

# Justification is required for these (BUILD_PLAN Phase 10).
JUSTIFICATION_NEEDED: Final = "A justification is required for {what}."


@dataclass(frozen=True)
class PrincipalFacts:
    object_id: str
    key: str  # id- token, safe to show
    label: str  # user- token or a redacted name
    kind: str
    enabled: bool | None = None
    last_sign_in: datetime | None = None
    sign_in_unknown_reason: str | None = None
    home_domain: str | None = None
    attributes: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GrantFacts:
    fingerprint: str
    principal: PrincipalFacts
    resource_key: str
    resource_name: str
    resource_kind: str
    privileged: bool
    assignment_type: str
    scope: str = "/"
    attributes: Mapping[str, Any] = field(default_factory=dict)

    @property
    def is_role(self) -> bool:
        return self.resource_kind == "directory_role" and self.assignment_type in ROLE_TYPES


@dataclass(frozen=True)
class Scope:
    """What a campaign reviews. ``group_keys`` None means every group."""

    groups: frozenset[str]
    group_keys: frozenset[str] | None = None

    @classmethod
    def everything(cls) -> Scope:
        return cls(frozenset(ITEM_GROUPS), None)

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Scope:
        keys = data.get("groupKeys")
        return cls(
            frozenset(str(g) for g in data.get("groups", []) if g in ITEM_GROUPS),
            None if keys is None else frozenset(str(k) for k in keys),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "groups": [g for g in ITEM_GROUPS if g in self.groups],
            "groupKeys": None if self.group_keys is None else sorted(self.group_keys),
        }


@dataclass(frozen=True)
class Context:
    """Tenant-wide facts the rules need, taken from the same snapshot."""

    taken_at: datetime
    pim_available: bool = False
    partner_domains: frozenset[str] = frozenset()
    break_glass: frozenset[str] = frozenset()  # object IDs
    global_admin_limit: int = DEFAULT_GLOBAL_ADMIN_LIMIT
    global_admin_count: int = 0
    # Resource key -> plain-English route to tier 0 (tier0_store.grant_routes).
    tier0_routes: Mapping[str, str] = field(default_factory=dict)
    # Principal key -> separation-of-duties matches (sod_store.matches_by_principal):
    # (rule id, rule title, lower-case names that carry each side, sentence).
    sod: Mapping[str, Sequence[SodHit]] = field(default_factory=dict)


@dataclass(frozen=True)
class SodHit:
    rule_id: str
    title: str
    through: frozenset[str]
    sentence: str


@dataclass(frozen=True)
class Recommendation:
    code: str
    message: str
    suggestion: Suggestion

    def to_json(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "suggestion": self.suggestion}


# ------------------------------------------------------------------ scope


def item_group(grant: GrantFacts, scope: Scope) -> ItemGroup | None:
    """The review group a grant falls in under ``scope``, or None if out of scope.

    A grant belongs to the first group that applies and is in scope: roles,
    then app permissions, then guests, then group memberships. A guest's group
    membership is reviewed as a guest when guests are in scope, otherwise as a
    member of a selected group.
    """
    candidates: list[ItemGroup] = []
    if grant.is_role:
        candidates.append("privileged_roles" if grant.privileged else "other_roles")
    if grant.assignment_type in APP_TYPES:
        candidates.append("app_permissions")
    if grant.principal.kind == "guest":
        candidates.append("guests")
    if grant.resource_kind == "group" and grant.assignment_type in ("member", "owner"):
        candidates.append("groups")
    for group in candidates:
        if group not in scope.groups:
            continue
        if (
            group == "groups"
            and scope.group_keys is not None
            and grant.resource_key not in scope.group_keys
        ):
            continue
        return group
    return None


def state_hash(grant: GrantFacts) -> str:
    """What a reviewer approved, beyond the grant's identity (ADR 0013).

    If any of this changes while the fingerprint stays the same, a past
    decision on the grant is stale: for example the account was disabled, or
    a role assignment gained an expiry.
    """
    body = {
        "enabled": grant.principal.enabled,
        "kind": grant.principal.kind,
        "privileged": grant.privileged,
        "attributes": dict(sorted(grant.attributes.items())),
    }
    data = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


# ---------------------------------------------------------- recommendations


def _day(value: datetime) -> str:
    return f"{value.day} {value.strftime('%b %Y')}"


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def expiring_credential(principal: PrincipalFacts, taken_at: datetime) -> datetime | None:
    """The earliest credential end within the warning window, if any."""
    soon = [
        end
        for c in principal.attributes.get("credentials", []) or []
        if isinstance(c, Mapping)
        and (end := _parse(c.get("endDateTime"))) is not None
        and taken_at <= end <= taken_at + timedelta(days=CREDENTIAL_WARNING_DAYS)
    ]
    return min(soon) if soon else None


def _domain_recognised(domain: str, partners: frozenset[str]) -> bool:
    domain = domain.lower()
    return any(domain == p or domain.endswith(f".{p}") for p in partners)


def recommend(grant: GrantFacts, ctx: Context) -> list[Recommendation]:
    """Deterministic recommendations for one grant (docs/review-rules.md)."""
    p = grant.principal
    out: list[Recommendation] = []
    if p.object_id in ctx.break_glass:
        out.append(
            Recommendation(
                "break_glass",
                "Marked as a break-glass account: keep it, and make sure every sign-in "
                "is alerted on.",
                "keep",
            )
        )
    if grant.is_role and p.enabled is False:
        out.append(
            Recommendation(
                "disabled_role_holder",
                f"This account is disabled but still holds {grant.resource_name}.",
                "revoke",
            )
        )
    if (
        grant.resource_key == GLOBAL_ADMIN_KEY
        and grant.assignment_type == "active"
        and ctx.global_admin_count > ctx.global_admin_limit
    ):
        out.append(
            Recommendation(
                "global_admin_count",
                f"{ctx.global_admin_count} accounts hold Global Administrator, more than "
                f"this tenant's limit of {ctx.global_admin_limit} "
                "(Microsoft recommends fewer than five).",
                "review",
            )
        )
    if (
        ctx.pim_available
        and grant.is_role
        and grant.privileged
        and grant.assignment_type == "active"
        and p.kind == "member"
        and p.object_id not in ctx.break_glass
    ):
        out.append(
            Recommendation(
                "standing_admin",
                f"Permanent {grant.resource_name} assignment, although the tenant has "
                "Entra ID P2, so it could be eligible through PIM instead.",
                "review",
            )
        )
    if p.kind == "guest" and p.last_sign_in is not None:
        idle = (ctx.taken_at - p.last_sign_in).days
        if idle >= GUEST_INACTIVE_DAYS:
            out.append(
                Recommendation(
                    "guest_inactive",
                    f"This guest hasn't signed in for {idle} days "
                    f"(last on {_day(p.last_sign_in)}).",
                    "revoke",
                )
            )
    if (
        p.kind == "guest"
        and ctx.partner_domains
        and p.home_domain
        and not _domain_recognised(p.home_domain, ctx.partner_domains)
    ):
        out.append(
            Recommendation(
                "guest_unrecognised_domain",
                f"This guest is from {p.home_domain}, which isn't a recognised partner domain.",
                "revoke",
            )
        )
    if p.kind == "service_principal" and p.attributes.get("registeredHere"):
        owners = p.attributes.get("owners") or []
        if grant.assignment_type in APP_TYPES and grant.privileged and not owners:
            out.append(
                Recommendation(
                    "app_privileged_no_owner",
                    f"{p.label} has {grant.resource_name} and no owner to answer for it.",
                    "revoke",
                )
            )
        expires = expiring_credential(p, ctx.taken_at)
        if expires is not None and grant.assignment_type in APP_TYPES:
            out.append(
                Recommendation(
                    "credential_expiring",
                    f"A credential of {p.label} expires on {_day(expires)}, within "
                    f"{CREDENTIAL_WARNING_DAYS} days.",
                    "review",
                )
            )
    for hit in ctx.sod.get(p.key, ()):
        if grant.resource_name.lower() in hit.through or _permission(grant) in hit.through:
            out.append(
                Recommendation(
                    "sod_conflict",
                    f"Separation of duties: {hit.sentence}",
                    "review",
                )
            )
    route = ctx.tier0_routes.get(grant.resource_key)
    if route and not (grant.is_role and grant.scope != "/"):
        out.append(
            Recommendation(
                "tier0_path",
                f"This grant is on a path to Global Administrator: {route}.",
                "review",
            )
        )
    return out


def _permission(grant: GrantFacts) -> str:
    """The bare permission value of an app permission grant ("Microsoft Graph: X" -> "x")."""
    return grant.resource_name.rsplit(": ", 1)[-1].lower()


def global_admin_count(grants: Iterable[GrantFacts]) -> int:
    return len(
        {
            g.principal.object_id
            for g in grants
            if g.resource_key == GLOBAL_ADMIN_KEY and g.assignment_type == "active"
        }
    )


def facts(grant: GrantFacts, ctx: Context) -> dict[str, Any]:
    """What the reviewer sees about the principal, frozen with the item."""
    p = grant.principal
    out: dict[str, Any] = {
        "enabled": p.enabled,
        "lastSignIn": p.last_sign_in.isoformat() if p.last_sign_in else None,
        "signInUnknownReason": p.sign_in_unknown_reason,
        "homeDomain": p.home_domain,
        "breakGlass": p.object_id in ctx.break_glass,
        "takenAt": ctx.taken_at.isoformat(),
    }
    if p.kind == "service_principal":
        expires = expiring_credential(p, ctx.taken_at)
        out["registeredHere"] = bool(p.attributes.get("registeredHere"))
        out["ownerCount"] = len(p.attributes.get("owners") or [])
        out["credentialExpiringSoon"] = expires.isoformat() if expires else None
    expiry = grant.attributes.get("expires")
    if expiry:
        out["assignmentExpires"] = expiry
    return out


# ------------------------------------------------------------- decisions


def justification_problem(decision: str, privileged: bool, justification: str | None) -> str | None:
    """None when the decision may be recorded as given, else what's missing."""
    if decision not in ("keep", "revoke", "needs_info"):
        return "The decision must be keep, revoke or needs info."
    text = (justification or "").strip()
    if decision == "revoke" and not text:
        return JUSTIFICATION_NEEDED.format(what="every revocation")
    if decision == "keep" and privileged and not text:
        return JUSTIFICATION_NEEDED.format(what="keeping privileged access")
    return None


# --------------------------------------------------------------- coverage


@dataclass(frozen=True)
class ReviewedItem:
    fingerprint: str
    state_hash: str
    decided_at: datetime
    decision: str


@dataclass(frozen=True)
class CompletedReview:
    campaign_id: str
    name: str
    completed_at: datetime
    scope: Scope
    items: Mapping[str, ReviewedItem]  # by fingerprint


@dataclass(frozen=True)
class CoverageRow:
    fingerprint: str
    status: Coverage
    reason: str
    campaign_id: str | None


def coverage_of(grant: GrantFacts, reviews: Sequence[CompletedReview]) -> CoverageRow:
    """Unreviewed, current or stale, against the newest review that covers the grant.

    ``reviews`` must be newest first. A grant that appeared after that review
    is unreviewed; a reviewed grant whose state changed since is stale.
    """
    for review in reviews:
        if item_group(grant, review.scope) is None:
            continue
        item = review.items.get(grant.fingerprint)
        when = _day(review.completed_at)
        if item is None:
            return CoverageRow(
                grant.fingerprint,
                "unreviewed",
                f"Appeared after the access review completed on {when}.",
                review.campaign_id,
            )
        state = review_state(
            ReviewedSnapshot(item.state_hash, item.decided_at),
            state_hash(grant),
            now=review.completed_at,
        )
        if state.is_current:
            return CoverageRow(
                grant.fingerprint,
                "current",
                f"Reviewed on {_day(item.decided_at)} ({item.decision.replace('_', ' ')}).",
                review.campaign_id,
            )
        return CoverageRow(
            grant.fingerprint,
            "stale",
            f"Changed since it was reviewed on {_day(item.decided_at)}"
            + (" (the account is now disabled)." if grant.principal.enabled is False else "."),
            review.campaign_id,
        )
    return CoverageRow(
        grant.fingerprint, "unreviewed", "No completed access review covers it yet.", None
    )
