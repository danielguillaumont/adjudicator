"""Access review campaigns (Excommunicado): create, decide, sheets, complete, coverage.

The rules live in ``access_review`` (pure); this module reads and writes the
database and the ledger. Every decision is its own ledger entry, including
bulk decisions and decisions imported from a reviewer sheet.
"""

from __future__ import annotations

import hashlib
import uuid
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from adjudicator import ledger, risk
from adjudicator.access_review import (
    DEFAULT_REVIEWERS,
    GLOBAL_ADMIN_KEY,
    GROUP_LABELS,
    ITEM_GROUPS,
    CompletedReview,
    Context,
    CoverageRow,
    GrantFacts,
    PrincipalFacts,
    ReviewedItem,
    Scope,
    SodHit,
    coverage_of,
    facts,
    global_admin_count,
    item_group,
    justification_problem,
    recommend,
    state_hash,
)
from adjudicator.artifacts import store_artifact
from adjudicator.keys import load_or_create_secret
from adjudicator.models import (
    AccessGrant,
    AccessSettings,
    Control,
    EvidenceItem,
    Framework,
    IdentitySnapshot,
    ReviewCampaign,
    ReviewItem,
    Tenant,
)
from adjudicator.provenance import canonical_bytes
from adjudicator.redaction import redact, token
from adjudicator.review_sheets import (
    SheetFormat,
    SheetRow,
    campaign_key,
    check_rows,
    read_sheet,
    signed,
    write_csv,
    write_xlsx,
)
from adjudicator.tier0_store import grant_routes

HMAC_KEY_REF: Final = "review-sheets.key/v1"
MAX_NAME: Final = 200
MAX_JUSTIFICATION: Final = 4000
REPORT_SCHEMA: Final = "adjudicator.access-review.v2"
# Where a completed access review counts as evidence (IDs only for SOC 2 and ISO).
EVIDENCE_CONTROLS: Final = {
    "nist-csf-2": ("PR.AA-05",),
    "soc2-tsc-2017": ("CC6.2", "CC6.3"),
    "iso-27001-2022": ("5.15", "5.18"),
}
DECISION_LABELS: Final = {"keep": "Keep", "revoke": "Revoke", "needs_info": "Needs info"}
ASSIGNMENT_WORDS: Final = {
    "active": "Active role",
    "eligible": "Eligible role (PIM)",
    "member": "Member",
    "owner": "Owner",
    "app_permission": "App permission",
    "delegated_grant": "Delegated permission",
}
KIND_WORDS: Final = {
    "member": "Member",
    "guest": "Guest",
    "service_principal": "App",
    "group": "Group",
}


class CampaignProblem(ValueError):
    """A campaign action can't be done as asked. The message is safe to show."""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _now(now: datetime | None) -> datetime:
    return _aware(now) if now is not None else datetime.now(UTC)


def _day(value: datetime) -> str:
    return f"{value.day} {value.strftime('%b %Y')}"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------- settings


def settings_for(session: Session, tenant: Tenant) -> AccessSettings:
    row = session.get(AccessSettings, tenant.id)
    return row if row is not None else AccessSettings(tenant_id=tenant.id)


def _clean_domain(value: str) -> str:
    domain = value.strip().lower().lstrip("@").rstrip(".")
    if not domain or len(domain) > 253 or " " in domain or "." not in domain:
        raise CampaignProblem(f"“{value}” isn't a domain name, such as partner.example.")
    return domain


def update_settings(
    session: Session,
    *,
    tenant: Tenant,
    partner_domains: Sequence[str],
    break_glass_keys: Sequence[str],
    global_admin_limit: int,
    actor: str,
    data_dir: Path,
) -> AccessSettings:
    """Partner domains, break-glass accounts (by key from the latest snapshot) and the GA limit."""
    if not 1 <= global_admin_limit <= 50:
        raise CampaignProblem("The Global Administrator limit must be between 1 and 50.")
    domains = sorted({_clean_domain(d) for d in partner_domains if d.strip()})
    snapshot = latest_snapshot(session, tenant)
    known: dict[str, str] = {}
    if snapshot is not None:
        for principal in _principals(session, snapshot):
            known[token("id", principal.object_id, tenant.redaction_salt)] = principal.object_id
    unknown = [k for k in break_glass_keys if k not in known]
    if unknown:
        raise CampaignProblem(
            "Break-glass accounts must be chosen from the latest identity snapshot; "
            f"{', '.join(unknown[:3])} isn't in it."
        )
    row = settings_for(session, tenant)
    row.partner_domains = domains
    row.break_glass_object_ids = sorted({known[k] for k in break_glass_keys})
    row.global_admin_limit = global_admin_limit
    row.updated_at = datetime.now(UTC)
    session.add(row)
    session.flush()
    ledger.append(
        session,
        entry_type="access.settings_changed",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "partnerDomains": domains,
            "breakGlass": sorted(set(break_glass_keys)),
            "globalAdminLimit": global_admin_limit,
        },
    )
    session.commit()
    return row


def settings_view(session: Session, tenant: Tenant) -> dict[str, Any]:
    row = settings_for(session, tenant)
    salt = tenant.redaction_salt
    return {
        "partnerDomains": list(row.partner_domains or []),
        "breakGlass": sorted(token("id", oid, salt) for oid in row.break_glass_object_ids or []),
        "globalAdminLimit": row.global_admin_limit or 4,
        "breakGlassChoices": _break_glass_choices(session, tenant),
    }


def _break_glass_choices(session: Session, tenant: Tenant) -> list[dict[str, Any]]:
    """Accounts holding Global Administrator in the latest snapshot, as tokens."""
    snapshot = latest_snapshot(session, tenant)
    if snapshot is None:
        return []
    out: dict[str, dict[str, Any]] = {}
    for g in snapshot_grant_facts(session, snapshot, tenant.redaction_salt):
        if g.resource_key == GLOBAL_ADMIN_KEY and g.principal.kind == "member":
            out[g.principal.key] = {
                "key": g.principal.key,
                "label": g.principal.label,
                "enabled": g.principal.enabled,
                "assignmentType": g.assignment_type,
            }
    return sorted(out.values(), key=lambda row: str(row["label"]))


# --------------------------------------------------------------- snapshot


def latest_snapshot(session: Session, tenant: Tenant) -> IdentitySnapshot | None:
    return session.scalar(
        select(IdentitySnapshot)
        .where(IdentitySnapshot.tenant_id == tenant.id)
        .order_by(IdentitySnapshot.taken_at.desc())
        .limit(1)
    )


def _principals(session: Session, snapshot: IdentitySnapshot) -> list[Any]:
    from adjudicator.models import Principal

    return list(session.scalars(select(Principal).where(Principal.snapshot_id == snapshot.id)))


def snapshot_grant_facts(
    session: Session, snapshot: IdentitySnapshot, salt: str
) -> list[GrantFacts]:
    rows = session.scalars(
        select(AccessGrant)
        .where(AccessGrant.snapshot_id == snapshot.id)
        .options(selectinload(AccessGrant.principal), selectinload(AccessGrant.resource))
    )
    out: list[GrantFacts] = []
    for g in rows:
        p, r = g.principal, g.resource
        person = p.kind in ("member", "guest")
        label = p.upn_redacted if person and p.upn_redacted else p.display_name_redacted
        out.append(
            GrantFacts(
                fingerprint=g.grant_fingerprint,
                principal=PrincipalFacts(
                    object_id=p.object_id,
                    key=token("id", p.object_id, salt),
                    label=label,
                    kind=p.kind,
                    enabled=p.enabled,
                    last_sign_in=_aware(p.last_sign_in) if p.last_sign_in else None,
                    sign_in_unknown_reason=p.sign_in_unknown_reason,
                    home_domain=p.home_domain,
                    attributes=dict(p.attributes or {}),
                ),
                resource_key=r.resource_key,
                resource_name=r.display_name,
                resource_kind=r.kind,
                privileged=r.privileged,
                assignment_type=g.assignment_type,
                scope=g.scope,
                attributes=dict(g.attributes or {}),
            )
        )
    return out


def _sod_hits(session: Session, snapshot: IdentitySnapshot, salt: str) -> dict[str, list[SodHit]]:
    from adjudicator.config import get_settings
    from adjudicator.sod import RuleProblem
    from adjudicator.sod_store import matches_by_principal, rules_for, snapshot_matches

    try:
        rules = rules_for(get_settings())
    except RuleProblem as problem:
        raise CampaignProblem(f"A separation-of-duties rule can't be used: {problem}") from problem
    return matches_by_principal(snapshot_matches(session, snapshot, salt, rules))


def context_for(
    snapshot: IdentitySnapshot,
    settings: AccessSettings,
    grants: Sequence[GrantFacts],
    tier0_routes: Mapping[str, str] | None = None,
    sod: Mapping[str, Sequence[SodHit]] | None = None,
) -> Context:
    roles_missing = any(m.get("section") == "roles" for m in snapshot.missing_scopes or [])
    return Context(
        taken_at=_aware(snapshot.taken_at),
        pim_available="pim" not in (snapshot.unknowns or {}) and not roles_missing,
        partner_domains=frozenset(settings.partner_domains or []),
        break_glass=frozenset(settings.break_glass_object_ids or []),
        global_admin_limit=settings.global_admin_limit or 4,
        global_admin_count=global_admin_count(grants),
        tier0_routes=dict(tier0_routes or {}),
        sod=dict(sod or {}),
    )


# ---------------------------------------------------------------- create


def group_choices(session: Session, tenant: Tenant) -> list[dict[str, Any]]:
    """Groups in the latest snapshot, by token, for choosing a campaign's scope."""
    snapshot = latest_snapshot(session, tenant)
    if snapshot is None:
        return []
    salt = tenant.redaction_salt
    members: Counter[str] = Counter()
    names: dict[str, str] = {}
    for g in snapshot_grant_facts(session, snapshot, salt):
        if g.resource_kind == "group":
            names[g.resource_key] = g.resource_name
            if g.assignment_type == "member":
                members[g.resource_key] += 1
    return sorted(
        (
            {"key": token("id", key, salt), "name": name, "members": members.get(key, 0)}
            for key, name in names.items()
        ),
        key=lambda row: str(row["name"]).lower(),
    )


def parse_scope(groups: Sequence[str], group_keys: Sequence[str] | None) -> Scope:
    """Scope from the API. Group keys arrive as id- tokens and are resolved on use."""
    unknown = [g for g in groups if g not in ITEM_GROUPS]
    if unknown:
        raise CampaignProblem(f"Unknown scope: {', '.join(unknown)}.")
    if not groups:
        raise CampaignProblem("Choose at least one kind of access to review.")
    return Scope(frozenset(groups), None if group_keys is None else frozenset(group_keys))


def _resolve_group_keys(scope: Scope, grants: Sequence[GrantFacts], salt: str) -> Scope:
    """The API names groups by id- token; turn them into resource keys."""
    if scope.group_keys is None:
        return scope
    by_token = {
        token("id", g.resource_key, salt): g.resource_key
        for g in grants
        if g.resource_kind == "group"
    }
    unknown = [k for k in scope.group_keys if k not in by_token and k not in by_token.values()]
    if unknown:
        raise CampaignProblem("A chosen group isn't in the latest identity snapshot.")
    keys = frozenset(by_token.get(k, k) for k in scope.group_keys)
    if "groups" in scope.groups and not keys:
        raise CampaignProblem("Choose at least one group, or don't review group memberships.")
    return Scope(scope.groups, keys)


@dataclass(frozen=True)
class PlannedItem:
    group: str
    grant: GrantFacts
    recommendations: list[dict[str, str]]
    facts: dict[str, Any]


def plan_items(grants: Sequence[GrantFacts], scope: Scope, ctx: Context) -> list[PlannedItem]:
    """The items a campaign with ``scope`` would freeze, in review order."""
    planned: list[PlannedItem] = []
    for grant in grants:
        group = item_group(grant, scope)
        if group is None:
            continue
        recs = [r.to_json() for r in recommend(grant, ctx)]
        item_facts = facts(grant, ctx)
        item_facts["risk"] = risk.assess(grant, ctx, [r["code"] for r in recs]).to_json()
        planned.append(PlannedItem(group, grant, recs, item_facts))

    def order(item: PlannedItem) -> tuple[int, int, int, int, str, str]:
        level = str(item.facts["risk"]["level"])
        revoke = any(r["suggestion"] == "revoke" for r in item.recommendations)
        return (
            ITEM_GROUPS.index(item.group),
            risk.LEVELS.index(level),
            -int(item.facts["risk"]["points"]),
            0 if revoke else (1 if item.recommendations else 2),
            item.grant.resource_name.lower(),
            item.grant.principal.label,
        )

    return sorted(planned, key=order)


def preview(session: Session, tenant: Tenant, scope: Scope) -> dict[str, Any]:
    snapshot = latest_snapshot(session, tenant)
    if snapshot is None:
        raise CampaignProblem(
            "There's no identity snapshot yet. Take one with `adj collect identity` first."
        )
    grants = snapshot_grant_facts(session, snapshot, tenant.redaction_salt)
    scope = _resolve_group_keys(scope, grants, tenant.redaction_salt)
    ctx = context_for(
        snapshot,
        settings_for(session, tenant),
        grants,
        grant_routes(session, snapshot, tenant.redaction_salt),
        _sod_hits(session, snapshot, tenant.redaction_salt),
    )
    items = plan_items(grants, scope, ctx)
    counts = Counter(i.group for i in items)
    return {
        "snapshotId": str(snapshot.id),
        "takenAt": snapshot.taken_at,
        "items": len(items),
        "byGroup": {g: counts.get(g, 0) for g in ITEM_GROUPS if g in scope.groups},
        "withRecommendations": sum(1 for i in items if i.recommendations),
    }


def create_campaign(
    session: Session,
    *,
    tenant: Tenant,
    name: str,
    scope: Scope,
    reviewers: dict[str, str] | None,
    due_at: datetime,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
    snapshot: IdentitySnapshot | None = None,
) -> ReviewCampaign:
    """Freeze items from the latest snapshot (or ``snapshot``) into a new campaign."""
    clean = " ".join(name.split())
    if not clean:
        raise CampaignProblem("Give the access review a name, such as “Q4 privileged access”.")
    if len(clean) > MAX_NAME:
        raise CampaignProblem(f"The name is longer than {MAX_NAME} characters.")
    when = _now(now)
    due = _aware(due_at)
    if due <= when:
        raise CampaignProblem("The due date must be in the future.")
    snapshot = snapshot or latest_snapshot(session, tenant)
    if snapshot is None:
        raise CampaignProblem(
            "There's no identity snapshot yet. Take one with `adj collect identity` first."
        )
    salt = tenant.redaction_salt
    grants = snapshot_grant_facts(session, snapshot, salt)
    scope = _resolve_group_keys(scope, grants, salt)
    ctx = context_for(
        snapshot,
        settings_for(session, tenant),
        grants,
        grant_routes(session, snapshot, tenant.redaction_salt),
        _sod_hits(session, snapshot, tenant.redaction_salt),
    )
    items = plan_items(grants, scope, ctx)
    if not items:
        raise CampaignProblem("Nothing in the latest snapshot matches this scope.")
    who = {g: (reviewers or {}).get(g, "").strip() or DEFAULT_REVIEWERS[g] for g in scope.groups}
    for label in who.values():
        if len(label) > 200:
            raise CampaignProblem("A reviewer name is longer than 200 characters.")
    campaign = ReviewCampaign(
        tenant_id=tenant.id,
        snapshot_id=snapshot.id,
        name=clean,
        scope=scope.to_json(),
        reviewers=who,
        due_at=due,
        status="open",
        hmac_key_ref=HMAC_KEY_REF,
        created_by=actor,
        created_at=when,
    )
    session.add(campaign)
    session.flush()
    for position, planned in enumerate(items):
        g = planned.grant
        session.add(
            ReviewItem(
                campaign_id=campaign.id,
                position=position,
                item_group=planned.group,
                reviewer_label=who[planned.group],
                grant_fingerprint=g.fingerprint,
                state_hash=state_hash(g),
                principal_object_id=g.principal.object_id,
                principal_key=g.principal.key,
                principal_label=g.principal.label,
                principal_kind=g.principal.kind,
                resource_key=g.resource_key,
                resource_name=g.resource_name,
                privileged=g.privileged,
                assignment_type=g.assignment_type,
                scope=g.scope,
                facts=planned.facts,
                recommendations=planned.recommendations,
            )
        )
    session.flush()
    counts = Counter(i.group for i in items)
    ledger.append(
        session,
        entry_type="campaign.created",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "name": clean,
            "snapshotId": str(snapshot.id),
            "scope": scope.to_json() | {"groupKeys": _scope_tokens(scope, salt)},
            "reviewers": who,
            "dueAt": due.isoformat(),
            "items": len(items),
            "byGroup": dict(sorted(counts.items())),
        },
    )
    session.commit()
    return campaign


def _scope_tokens(scope: Scope, salt: str) -> list[str] | None:
    if scope.group_keys is None:
        return None
    return sorted(token("id", k, salt) for k in scope.group_keys)


# ---------------------------------------------------------------- reading


def get_campaign(session: Session, tenant: Tenant, campaign_id: uuid.UUID) -> ReviewCampaign:
    campaign = session.get(ReviewCampaign, campaign_id)
    if campaign is None or campaign.tenant_id != tenant.id:
        raise LookupError("This access review doesn't exist.")
    return campaign


def list_campaigns(session: Session, tenant: Tenant) -> list[ReviewCampaign]:
    return list(
        session.scalars(
            select(ReviewCampaign)
            .where(ReviewCampaign.tenant_id == tenant.id)
            .order_by(ReviewCampaign.created_at.desc())
        )
    )


def effective_status(campaign: ReviewCampaign, now: datetime | None = None) -> str:
    if campaign.status == "completed":
        return "completed"
    return "overdue" if _aware(campaign.due_at) < _now(now) else "open"


def progress(items: Iterable[ReviewItem]) -> dict[str, int]:
    counts = Counter(i.decision or "undecided" for i in items)
    return {k: counts.get(k, 0) for k in ("keep", "revoke", "needs_info", "undecided")}


def campaign_summary(
    campaign: ReviewCampaign, salt: str, now: datetime | None = None
) -> dict[str, Any]:
    items = list(campaign.items)
    return {
        "id": str(campaign.id),
        "name": campaign.name,
        "snapshotId": str(campaign.snapshot_id),
        "scope": _report_scope(campaign.scope, salt),
        "reviewers": campaign.reviewers,
        "dueAt": campaign.due_at,
        "createdAt": campaign.created_at,
        "createdBy": campaign.created_by,
        "completedAt": campaign.completed_at,
        "status": effective_status(campaign, now),
        "items": len(items),
        "progress": progress(items),
        "privilegedItems": sum(1 for i in items if i.privileged),
    }


def item_view(item: ReviewItem, current: dict[str, str] | None) -> dict[str, Any]:
    """One item. ``current`` maps fingerprint to state hash in the latest snapshot."""
    if current is None:
        review_status = None
    elif item.grant_fingerprint not in current:
        review_status = "removed"
    else:
        review_status = "current" if current[item.grant_fingerprint] == item.state_hash else "stale"
    return {
        "id": str(item.id),
        "group": item.item_group,
        "reviewer": item.reviewer_label,
        "fingerprint": item.grant_fingerprint,
        "principal": {
            "key": item.principal_key,
            "label": item.principal_label,
            "kind": item.principal_kind,
        },
        "resource": {"name": item.resource_name, "privileged": item.privileged},
        "assignmentType": item.assignment_type,
        "facts": item.facts,
        "recommendations": item.recommendations,
        "decision": item.decision,
        "justification": item.justification,
        "decidedBy": item.decided_by,
        "decidedAt": item.decided_at,
        "reviewStatus": review_status,
    }


def current_states(session: Session, tenant: Tenant) -> dict[str, str] | None:
    snapshot = latest_snapshot(session, tenant)
    if snapshot is None:
        return None
    return {
        g.fingerprint: state_hash(g)
        for g in snapshot_grant_facts(session, snapshot, tenant.redaction_salt)
    }


def campaign_detail(
    session: Session, tenant: Tenant, campaign: ReviewCampaign, now: datetime | None = None
) -> dict[str, Any]:
    current = current_states(session, tenant)
    snapshot = session.get(IdentitySnapshot, campaign.snapshot_id)
    return campaign_summary(campaign, tenant.redaction_salt, now) | {
        "snapshotTakenAt": snapshot.taken_at if snapshot else None,
        "groupLabels": {g: GROUP_LABELS[g] for g in campaign.scope.get("groups", [])},
        "itemList": [item_view(i, current) for i in campaign.items],
        "evidence": _evidence_links(session, campaign),
    }


def _evidence_links(session: Session, campaign: ReviewCampaign) -> list[dict[str, str]]:
    if campaign.report_sha256 is None:
        return []
    rows = session.execute(
        select(Framework.key, Framework.name, Control.ref)
        .join(Control, Control.framework_id == Framework.id)
        .join(EvidenceItem, EvidenceItem.control_id == Control.id)
        .where(
            EvidenceItem.tenant_id == campaign.tenant_id,
            EvidenceItem.artifact_sha256 == campaign.report_sha256,
            EvidenceItem.kind == "access_review",
        )
        .order_by(Framework.key, Control.ref)
    ).all()
    return [{"framework": key, "frameworkName": name, "controlRef": ref} for key, name, ref in rows]


# --------------------------------------------------------------- decisions


def _open(campaign: ReviewCampaign) -> None:
    if campaign.status == "completed":
        raise CampaignProblem("This access review is completed; its decisions can't change.")


def decide(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    item_ids: Sequence[uuid.UUID],
    decision: str,
    justification: str | None,
    actor: str,
    data_dir: Path,
    via: str = "app",
    now: datetime | None = None,
    commit: bool = True,
) -> list[ReviewItem]:
    """Record one decision on one or more items. Each item gets its own ledger entry."""
    _open(campaign)
    if not item_ids:
        raise CampaignProblem("Choose at least one item.")
    text = (justification or "").strip()
    if len(text) > MAX_JUSTIFICATION:
        raise CampaignProblem(f"The justification is longer than {MAX_JUSTIFICATION} characters.")
    by_id = {i.id: i for i in campaign.items}
    missing = [i for i in item_ids if i not in by_id]
    if missing:
        raise CampaignProblem("An item isn't part of this access review.")
    chosen = [by_id[i] for i in dict.fromkeys(item_ids)]
    for item in chosen:
        problem = justification_problem(decision, item.privileged, text)
        if problem:
            raise CampaignProblem(problem)
    when = _now(now)
    bulk = len(chosen) > 1
    for item in chosen:
        if item.decision == decision and (item.justification or "") == text:
            continue
        item.decision = decision
        item.justification = text or None
        item.decided_by = actor
        item.decided_at = when
        session.flush()
        ledger.append(
            session,
            entry_type="review.decided",
            tenant_id=tenant.id,
            actor=actor,
            data_dir=data_dir,
            payload={
                "campaignId": str(campaign.id),
                "itemId": str(item.id),
                "grantFingerprint": item.grant_fingerprint,
                "principal": item.principal_label,
                "resource": item.resource_name,
                "assignmentType": item.assignment_type,
                "decision": decision,
                "justificationSha256": _sha(text) if text else None,
                "via": via,
                "bulk": bulk,
                "decidedAt": when.isoformat(),
            },
        )
    if commit:
        session.commit()
    return chosen


# ------------------------------------------------------ delegation, reminders


def delegate(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    item_ids: Sequence[uuid.UUID],
    to_reviewer: str,
    actor: str,
    data_dir: Path,
) -> list[ReviewItem]:
    """Hand undecided items to another reviewer. Decided items stay with whoever decided."""
    _open(campaign)
    target = " ".join(to_reviewer.split())
    if not target:
        raise CampaignProblem("Name the reviewer to delegate to.")
    if len(target) > 200:
        raise CampaignProblem("A reviewer name is longer than 200 characters.")
    by_id = {i.id: i for i in campaign.items}
    if not item_ids or any(i not in by_id for i in item_ids):
        raise CampaignProblem("Choose items that are part of this access review.")
    chosen = [by_id[i] for i in dict.fromkeys(item_ids)]
    decided = [i for i in chosen if i.decision in ("keep", "revoke")]
    if decided:
        raise CampaignProblem(
            f"{len(decided)} of the chosen items already have a decision; "
            "only undecided items can be delegated."
        )
    moved = [i for i in chosen if i.reviewer_label != target]
    if not moved:
        raise CampaignProblem(f"Those items are already with {target}.")
    sources = sorted({i.reviewer_label for i in moved})
    for item in moved:
        item.reviewer_label = target
    session.flush()
    ledger.append(
        session,
        entry_type="campaign.delegated",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "name": campaign.name,
            "from": sources,
            "to": target,
            "items": len(moved),
            "itemIds": sorted(str(i.id) for i in moved),
        },
    )
    session.commit()
    return moved


def remind(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> dict[str, int]:
    """Record a reminder for every reviewer with items waiting. Returns reviewer -> items left.

    Adjudicator doesn't send the reminder itself: the ledger records that it was due
    and who it went to, and the screen shows the list to pass on.
    """
    _open(campaign)
    waiting: Counter[str] = Counter(
        i.reviewer_label for i in campaign.items if i.decision not in ("keep", "revoke")
    )
    if not waiting:
        raise CampaignProblem("Every item has a decision; there's nobody to remind.")
    when = _now(now)
    days_left = (_aware(campaign.due_at) - when).days
    ledger.append(
        session,
        entry_type="campaign.reminded",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "name": campaign.name,
            "reviewers": dict(sorted(waiting.items())),
            "dueAt": _aware(campaign.due_at).isoformat(),
            "daysLeft": days_left,
        },
    )
    session.commit()
    return dict(sorted(waiting.items()))


# ----------------------------------------------------------------- sheets


def _sheet_key(data_dir: Path, campaign: ReviewCampaign) -> bytes:
    return campaign_key(load_or_create_secret(data_dir), str(campaign.id))


def _sheet_row(item: ReviewItem) -> SheetRow:
    return SheetRow(
        item=str(item.id),
        reviewer=item.reviewer_label,
        principal=item.principal_label,
        kind=KIND_WORDS.get(item.principal_kind, item.principal_kind),
        access=item.resource_name,
        type=ASSIGNMENT_WORDS.get(item.assignment_type, item.assignment_type),
        privileged="Yes" if item.privileged else "No",
        risk=risk.sheet_text((item.facts or {}).get("risk")),
        recommendation=" ".join(r["message"] for r in item.recommendations or []),
        decision=DECISION_LABELS[item.decision].lower() if item.decision else "",
        justification=item.justification or "",
    )


def export_sheet(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    reviewer: str | None,
    fmt: SheetFormat,
    actor: str,
    data_dir: Path,
) -> tuple[bytes, str, str]:
    """A reviewer's items as XLSX or CSV: (bytes, filename, media type)."""
    _open(campaign)
    items = [i for i in campaign.items if reviewer is None or i.reviewer_label == reviewer]
    if not items:
        raise CampaignProblem(f"No items in this access review are assigned to “{reviewer}”.")
    key = _sheet_key(data_dir, campaign)
    rows = [signed(key, _sheet_row(i)) for i in items]
    due = _day(_aware(campaign.due_at))
    if fmt == "xlsx":
        data = write_xlsx(rows, campaign=campaign.name, due=due)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        data = write_csv(rows)
        media = "text/csv; charset=utf-8"
    slug = "".join(c if c.isalnum() else "-" for c in (reviewer or "all").lower()).strip("-")
    filename = f"access-review-{str(campaign.id)[:8]}-{slug or 'reviewer'}.{fmt}"
    ledger.append(
        session,
        entry_type="campaign.sheet_exported",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "reviewer": reviewer,
            "format": fmt,
            "rows": len(rows),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    )
    session.commit()
    return data, filename, media


@dataclass(frozen=True)
class SheetImport:
    rows: int
    decided: int
    unchanged: int


def import_sheet(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    data: bytes,
    filename: str,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> SheetImport:
    """Apply a filled-in sheet. All or nothing: any refused row means nothing is applied."""
    _open(campaign)
    rows = read_sheet(data, filename)
    key = _sheet_key(data_dir, campaign)
    by_id = {str(i.id): i for i in campaign.items}
    decisions, problems = check_rows(rows, key, by_id)
    for d in decisions:
        item = by_id[d.item_id]
        problem = justification_problem(d.decision, item.privileged, d.justification)
        if problem:
            problems.append(f"Row {d.number}: {problem}")
        elif len(d.justification) > MAX_JUSTIFICATION:
            problems.append(f"Row {d.number}: the justification is too long.")
    if problems:
        shown = problems[:5]
        more = f" And {len(problems) - 5} more." if len(problems) > 5 else ""
        raise CampaignProblem("Nothing was imported. " + " ".join(shown) + more)
    decided = unchanged = 0
    for d in decisions:
        item = by_id[d.item_id]
        if item.decision == d.decision and (item.justification or "") == d.justification:
            unchanged += 1
            continue
        decide(
            session,
            tenant=tenant,
            campaign=campaign,
            item_ids=[item.id],
            decision=d.decision,
            justification=d.justification,
            actor=f"{item.reviewer_label} (offline sheet)",
            data_dir=data_dir,
            via="sheet",
            now=now,
            commit=False,
        )
        decided += 1
    ledger.append(
        session,
        entry_type="campaign.sheet_imported",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "sha256": hashlib.sha256(data).hexdigest(),
            "rows": len(rows),
            "decided": decided,
            "unchanged": unchanged,
        },
    )
    session.commit()
    return SheetImport(len(rows), decided, unchanged)


# --------------------------------------------------------------- complete


def _report_scope(scope: dict[str, Any], salt: str) -> dict[str, Any]:
    keys = scope.get("groupKeys")
    tokens = None if keys is None else sorted(token("id", k, salt) for k in keys)
    return {"groups": scope.get("groups", []), "groupKeys": tokens}


def report(
    campaign: ReviewCampaign, tenant: Tenant, quality: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The completed review as evidence: redacted, with every decision and how it was made."""
    salt = tenant.redaction_salt
    items = list(campaign.items)
    redacted_quality = None
    if quality is not None:
        redacted_quality = quality | {
            "reviewers": [
                r | {"actor": redact(r["actor"], salt)} for r in quality.get("reviewers", [])
            ],
            "rubberStamps": [redact(a, salt) for a in quality.get("rubberStamps", [])],
        }
    return {
        "schema": REPORT_SCHEMA,
        "campaignId": str(campaign.id),
        "name": campaign.name,
        "tenant": tenant.display_name,
        "snapshotId": str(campaign.snapshot_id),
        "scope": _report_scope(campaign.scope, salt),
        "reviewers": campaign.reviewers,
        "createdAt": _aware(campaign.created_at).isoformat(),
        "dueAt": _aware(campaign.due_at).isoformat(),
        "completedAt": _aware(campaign.completed_at).isoformat() if campaign.completed_at else None,
        "counts": progress(items),
        "items": [
            {
                "itemId": str(i.id),
                "group": i.item_group,
                "reviewer": i.reviewer_label,
                "grantFingerprint": i.grant_fingerprint,
                "principal": i.principal_label,
                "principalKind": i.principal_kind,
                "resource": i.resource_name,
                "privileged": i.privileged,
                "assignmentType": i.assignment_type,
                "recommendations": [r["code"] for r in i.recommendations or []],
                "risk": ((i.facts or {}).get("risk") or {}).get("level"),
                "decision": i.decision,
                "justification": redact(i.justification, salt) if i.justification else None,
                "decidedBy": redact(i.decided_by or "", salt) or None,
                "decidedAt": _aware(i.decided_at).isoformat() if i.decided_at else None,
            }
            for i in items
        ],
        "quality": redacted_quality,
    }


def complete(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> ReviewCampaign:
    """Close the review: every item kept or revoked. The report becomes evidence."""
    _open(campaign)
    counts = progress(campaign.items)
    waiting = counts["undecided"] + counts["needs_info"]
    if waiting:
        raise CampaignProblem(
            f"{waiting} item{'s' if waiting != 1 else ''} still need{'' if waiting != 1 else 's'} "
            "a keep or revoke decision before the review can be completed."
        )
    when = _now(now)
    campaign.status = "completed"
    campaign.completed_at = when
    from adjudicator.review_quality_store import campaign_quality

    quality = campaign_quality(session, campaign).to_json()
    data = canonical_bytes(report(campaign, tenant, quality))
    artifact = store_artifact(session, data_dir, data, "application/json")
    campaign.report_sha256 = artifact.sha256
    session.flush()
    ledger.append(
        session,
        entry_type="campaign.completed",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "name": campaign.name,
            "artifactSha256": artifact.sha256,
            "items": len(campaign.items),
            "counts": counts,
        },
    )
    title = f"Access review “{campaign.name}”, completed {_day(when)}"
    controls = session.execute(
        select(Framework, Control).join(Control, Control.framework_id == Framework.id)
    ).all()
    for framework, control in controls:
        if control.ref not in EVIDENCE_CONTROLS.get(framework.key, ()):
            continue
        item = EvidenceItem(
            tenant_id=tenant.id,
            kind="access_review",
            artifact_sha256=artifact.sha256,
            control_id=control.id,
            collected_at=when,
            title=title,
            created_at=when,
        )
        session.add(item)
        session.flush()
        ledger.append(
            session,
            entry_type="document.added",
            tenant_id=tenant.id,
            actor=actor,
            data_dir=data_dir,
            payload={
                "evidenceId": str(item.id),
                "framework": framework.key,
                "controlRef": control.ref,
                "kind": "access_review",
                "title": title,
                "artifactSha256": artifact.sha256,
                "mediaType": "application/json",
                "size": len(data),
                "campaignId": str(campaign.id),
            },
        )
    # Excommunication: one planned revocation per revoke decision (Phase 11).
    from adjudicator.remediation_store import plan_on_completion

    plan_on_completion(
        session, tenant=tenant, campaign=campaign, data_dir=data_dir, actor=actor, now=when
    )
    session.commit()
    return campaign


# --------------------------------------------------------------- coverage


def completed_reviews(session: Session, tenant: Tenant) -> list[CompletedReview]:
    """Completed campaigns, newest first, ready for ``coverage_of``."""
    campaigns = session.scalars(
        select(ReviewCampaign)
        .where(ReviewCampaign.tenant_id == tenant.id, ReviewCampaign.status == "completed")
        .order_by(ReviewCampaign.completed_at.desc())
        .options(selectinload(ReviewCampaign.items))
    )
    out: list[CompletedReview] = []
    for c in campaigns:
        if c.completed_at is None:
            continue
        out.append(
            CompletedReview(
                campaign_id=str(c.id),
                name=c.name,
                completed_at=_aware(c.completed_at),
                scope=Scope.from_json(c.scope),
                items={
                    i.grant_fingerprint: ReviewedItem(
                        i.grant_fingerprint,
                        i.state_hash,
                        _aware(i.decided_at or c.completed_at),
                        i.decision or "keep",
                    )
                    for i in c.items
                },
            )
        )
    return out


def coverage(session: Session, tenant: Tenant, now: datetime | None = None) -> dict[str, Any]:
    """Review status of every grant in the latest snapshot, and a one-line summary."""
    snapshot = latest_snapshot(session, tenant)
    campaigns = list_campaigns(session, tenant)
    open_count = sum(1 for c in campaigns if effective_status(c, now) == "open")
    overdue = sum(1 for c in campaigns if effective_status(c, now) == "overdue")
    if snapshot is None:
        return {
            "snapshot": None,
            "lastReview": None,
            "counts": None,
            "openCampaigns": open_count,
            "overdueCampaigns": overdue,
            "summary": "No identity snapshot yet.",
            "grants": [],
        }
    salt = tenant.redaction_salt
    grants = snapshot_grant_facts(session, snapshot, salt)
    reviews = completed_reviews(session, tenant)
    rows: list[tuple[GrantFacts, CoverageRow]] = [(g, coverage_of(g, reviews)) for g in grants]
    counts = Counter(row.status for _, row in rows)
    # "Unreviewed since the review" means it appeared after a review that covers it;
    # grants no review has ever covered are counted separately.
    since = [(g, r) for g, r in rows if r.status == "unreviewed" and r.campaign_id is not None]
    never = [(g, r) for g, r in rows if r.status == "unreviewed" and r.campaign_id is None]
    privileged_unreviewed = sum(1 for g, _ in since if g.privileged)
    privileged_never = sum(1 for g, _ in never if g.privileged)
    last = reviews[0] if reviews else None
    if last is None:
        summary = "No access review has been completed yet."
    elif privileged_unreviewed:
        plural = "s" if privileged_unreviewed != 1 else ""
        summary = (
            f"{privileged_unreviewed} privileged grant{plural} unreviewed since the "
            f"{_day(last.completed_at)} review."
        )
    else:
        summary = f"No new privileged access since the {_day(last.completed_at)} review."
    shown = [
        (g, r) for g, r in rows if r.status != "current" and (r.status == "stale" or g.privileged)
    ]

    # New since a review first, then changed since a review, then never covered.
    def _order(pair: tuple[GrantFacts, CoverageRow]) -> tuple[int, str, str]:
        grant, row = pair
        rank = 1 if row.status == "stale" else 0 if row.campaign_id is not None else 2
        return (rank, grant.resource_name, grant.principal.label)

    shown.sort(key=_order)
    return {
        "snapshot": {"id": str(snapshot.id), "takenAt": snapshot.taken_at},
        "lastReview": None
        if last is None
        else {"id": last.campaign_id, "name": last.name, "completedAt": last.completed_at},
        "counts": {
            "unreviewed": counts.get("unreviewed", 0),
            "current": counts.get("current", 0),
            "stale": counts.get("stale", 0),
            "privilegedUnreviewed": privileged_unreviewed,
            "notCovered": len(never),
            "privilegedNotCovered": privileged_never,
        },
        "openCampaigns": open_count,
        "overdueCampaigns": overdue,
        "summary": summary,
        "grants": [
            {
                "fingerprint": g.fingerprint,
                "status": r.status,
                "reason": r.reason,
                "principal": {
                    "key": g.principal.key,
                    "label": g.principal.label,
                    "kind": g.principal.kind,
                },
                "resource": {"name": g.resource_name, "privileged": g.privileged},
                "assignmentType": g.assignment_type,
            }
            for g, r in shown
        ],
    }
