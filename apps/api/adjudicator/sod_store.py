"""Separation-of-duties matches for a stored identity snapshot (v4 M3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.access_review import SodHit
from adjudicator.config import Settings
from adjudicator.identity_store import principal_view
from adjudicator.models import AccessGrant, IdentitySnapshot, Principal, Resource
from adjudicator.sod import Holdings, Match, Rule, evaluate, load_rules

HOW = {"active": "active", "eligible": "eligible (PIM)"}


def rule_dirs(settings: Settings) -> list[Path]:
    """Built-in rules, then the tenant's own (``<data dir>/sod``)."""
    return [settings.catalog_dir / "sod", settings.data_dir / "sod"]


def holdings_for(session: Session, snapshot: IdentitySnapshot, salt: str) -> Holdings:
    principals = list(
        session.scalars(select(Principal).where(Principal.snapshot_id == snapshot.id))
    )
    by_object = {p.object_id: p for p in principals}
    keys = {p.id: principal_view(p, salt)["key"] for p in principals}
    holdings = Holdings(
        labels={keys[p.id]: (p.display_name_redacted, p.kind) for p in principals},
        group_names={keys[p.id]: p.display_name_redacted for p in principals if p.kind == "group"},
    )
    rows = session.execute(
        select(AccessGrant, Resource)
        .join(Resource, AccessGrant.resource_id == Resource.id)
        .where(AccessGrant.snapshot_id == snapshot.id)
    ).all()
    for grant, resource in rows:
        holder = keys[grant.principal_id]
        if resource.kind == "directory_role":
            if grant.scope != "/":
                continue  # a role scoped to an administrative unit or one app isn't the role
            how = HOW.get(grant.assignment_type, grant.assignment_type)
            holdings.roles.setdefault(holder, []).append((resource.display_name, how))
        elif resource.kind == "group" and grant.assignment_type == "member":
            group = by_object.get(resource.resource_key.removeprefix("group:"))
            if group is not None:
                holdings.member_of.setdefault(holder, set()).add(keys[group.id])
        elif resource.kind == "app_role" and grant.assignment_type == "app_permission":
            permission = str((resource.attributes or {}).get("permission") or "")
            if permission:
                holdings.permissions.setdefault(holder, set()).add(permission)
    return holdings


def snapshot_matches(
    session: Session, snapshot: IdentitySnapshot, salt: str, rules: list[Rule]
) -> list[Match]:
    return evaluate(rules, holdings_for(session, snapshot, salt))


def rules_for(settings: Settings) -> list[Rule]:
    return load_rules(rule_dirs(settings))


def rule_json(rule: Rule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "title": rule.title,
        "why": rule.why,
        "sides": [
            {"name": s.name, "items": [f"{kind[:-1]}: {value}" for kind, value in s.items()]}
            for s in rule.sides
        ],
        "sources": list(rule.sources),
        "frameworks": {k: list(v) for k, v in rule.frameworks.items()},
        "origin": rule.origin,
    }


def match_json(match: Match) -> dict[str, Any]:
    return {
        "ruleId": match.rule.id,
        "ruleTitle": match.rule.title,
        "key": match.key,
        "label": match.label,
        "kind": match.kind,
        "sides": [{"name": s.name, "via": list(s.via)} for s in match.sides],
        "sentence": match.sentence(),
    }


def matches_by_principal(matches: list[Match]) -> dict[str, list[SodHit]]:
    out: dict[str, list[SodHit]] = {}
    for match in matches:
        through = frozenset().union(*(side.through for side in match.sides))
        out.setdefault(match.key, []).append(
            SodHit(match.rule.id, match.rule.title, through, match.sentence())
        )
    return out
