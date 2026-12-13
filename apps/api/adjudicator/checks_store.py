"""Custom checks over a stored identity snapshot (v5 M0): records, runs and mappings."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from adjudicator.campaigns import settings_for, snapshot_grant_facts
from adjudicator.checks import Check, Result, evaluate, load_checks
from adjudicator.config import Settings
from adjudicator.models import IdentitySnapshot, Tenant
from adjudicator.tier0_store import grant_routes, snapshot_paths

FIELDS_GRANTS = (
    "label",
    "principal.kind",
    "principal.enabled",
    "principal.guest",
    "principal.home_domain",
    "principal.days_since_sign_in",
    "principal.break_glass",
    "principal.tier0",
    "principal.owner_count",
    "resource.kind",
    "resource.name",
    "resource.privileged",
    "resource.tier0",
    "assignment",
    "scope",
)
FIELDS_PRINCIPALS = (
    "label",
    "kind",
    "enabled",
    "guest",
    "home_domain",
    "days_since_sign_in",
    "break_glass",
    "tier0",
    "owner_count",
    "roles",
    "groups",
    "permissions",
)


def check_dirs(settings: Settings) -> list[Path]:
    """Built-in checks, then the tenant's own (``<data dir>/checks``)."""
    return [settings.catalog_dir / "checks", settings.data_dir / "checks"]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def snapshot_records(
    session: Session, snapshot: IdentitySnapshot, tenant: Tenant
) -> dict[str, list[dict[str, Any]]]:
    """Records per target. Unknown data (sign-in without the licence) is left out, not guessed."""
    salt = tenant.redaction_salt
    grants = snapshot_grant_facts(session, snapshot, salt)
    break_glass = set(settings_for(session, tenant).break_glass_object_ids or [])
    tier0_keys = {p.node.key for p in snapshot_paths(session, snapshot, salt)}
    routes = grant_routes(session, snapshot, salt)
    taken = _aware(snapshot.taken_at)

    def principal_fields(g: Any) -> dict[str, Any]:
        p = g.principal
        out: dict[str, Any] = {
            "kind": p.kind,
            "guest": p.kind == "guest",
            "break_glass": p.object_id in break_glass,
            "tier0": p.key in tier0_keys,
        }
        if p.enabled is not None:
            out["enabled"] = p.enabled
        if p.home_domain:
            out["home_domain"] = p.home_domain
        if p.last_sign_in is not None:
            out["days_since_sign_in"] = (taken - _aware(p.last_sign_in)).days
        if p.kind == "service_principal":
            out["owner_count"] = len(p.attributes.get("owners") or [])
        return out

    grant_rows: list[dict[str, Any]] = []
    people: dict[str, dict[str, Any]] = {}
    for g in grants:
        fields = principal_fields(g)
        row: dict[str, Any] = {"label": g.principal.label}
        row.update({f"principal.{k}": v for k, v in fields.items()})
        route = routes.get(g.resource_key)
        row.update(
            {
                "resource.kind": g.resource_kind,
                "resource.name": g.resource_name,
                "resource.privileged": g.privileged,
                "resource.tier0": bool(route) and not (g.is_role and g.scope != "/"),
                "assignment": g.assignment_type,
                "scope": g.scope,
            }
        )
        grant_rows.append(row)
        person = people.setdefault(
            g.principal.key,
            {"label": g.principal.label, **fields, "roles": [], "groups": [], "permissions": []},
        )
        if g.resource_kind == "directory_role" and g.scope == "/":
            person["roles"].append(g.resource_name)
        elif g.resource_kind == "group" and g.assignment_type == "member":
            person["groups"].append(g.resource_name)
        elif g.assignment_type == "app_permission":
            person["permissions"].append(g.resource_name.rsplit(": ", 1)[-1])
    return {"grants": grant_rows, "principals": sorted(people.values(), key=lambda r: r["label"])}


def ca_records(session: Session, tenant: Tenant, data_dir: Path) -> list[dict[str, Any]] | None:
    """Records for the ``ca_policies`` target, or None without a Conditional Access snapshot."""
    from adjudicator.ca_store import content, latest
    from adjudicator.conditional_access import check_record

    snapshot = latest(session, tenant)
    if snapshot is None:
        return None
    return [check_record(p) for p in content(session, data_dir, snapshot)["policies"]]


def auth_method_records(
    session: Session, tenant: Tenant, data_dir: Path
) -> list[dict[str, Any]] | None:
    """Records for the ``auth_methods`` target, or None without a snapshot."""
    from adjudicator.posture import method_record
    from adjudicator.posture_store import auth_content, auth_snapshots

    found = auth_snapshots(session, tenant)
    if not found:
        return None
    return [method_record(m) for m in auth_content(session, data_dir, found[0])["methods"]]


def run_checks(
    session: Session,
    snapshot: IdentitySnapshot,
    tenant: Tenant,
    checks: Sequence[Check],
    data_dir: Path,
) -> list[Result]:
    records: dict[str, list[dict[str, Any]] | None] = dict(
        snapshot_records(session, snapshot, tenant)
    )
    records["ca_policies"] = ca_records(session, tenant, data_dir)
    records["auth_methods"] = auth_method_records(session, tenant, data_dir)
    results: list[Result] = []
    for check in checks:
        rows = records[check.target]
        if rows is None:
            missing = {
                "ca_policies": "No Conditional Access snapshot yet (adj collect ca).",
                "auth_methods": "No authentication methods snapshot (adj collect auth-methods).",
            }
            results.append(Result(check, "unknown", missing.get(check.target, "No data yet.")))
        else:
            results.append(evaluate(check, rows))
    return results


def checks_for(settings: Settings) -> list[Check]:
    return load_checks(check_dirs(settings))


def ensure_tenant_mappings(
    session: Session, checks: Sequence[Check], *, actor: str, data_dir: Path
) -> int:
    """Owner mappings for the tenant's own checks, loaded from ``<data dir>/checks``
    (built-in ones sync as curated mappings with the catalogs).

    Each is ledgered like an owner's mapping decision; an existing mapping, approved or
    rejected, is left alone.
    """
    from sqlalchemy import select

    from adjudicator.frameworks import MappingProblem, add_owner_mapping
    from adjudicator.models import Control, Framework, Mapping

    added = 0
    for check in checks:
        for framework, refs in check.controls.items():
            for ref in refs:
                exists = session.scalar(
                    select(Mapping.id)
                    .join(Control, Control.id == Mapping.control_id)
                    .join(Framework, Framework.id == Control.framework_id)
                    .where(
                        Mapping.check_ref == check.check_ref,
                        Framework.key == framework,
                        Control.ref == ref,
                    )
                )
                if exists is not None:
                    continue
                try:
                    add_owner_mapping(
                        session,
                        check_ref=check.check_ref,
                        framework_key=framework,
                        control_ref=ref,
                        rationale=f"Your custom check {check.id} ({check.origin}): {check.title}",
                        actor=actor,
                        data_dir=data_dir,
                    )
                except MappingProblem:
                    continue
                added += 1
    return added
