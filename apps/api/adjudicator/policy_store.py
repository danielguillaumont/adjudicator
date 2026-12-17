"""Apply a policy repository and show drift from it (v5 M3, ADR 0037).

``current`` reads what Adjudicator holds now as a policy document; ``plan`` compares it
with a repository and lists problems that would stop a sync; ``sync`` applies the
repository in one transaction and ledgers it with the commit; ``drift`` compares the
database with what the latest sync applied, so a change made in the UI meanwhile shows.

Nothing is deleted: a mapping missing from the repository is rejected, an exception
missing from it is ended (its expiry becomes now), and a rule file missing from it is
moved aside to ``<data dir>/<checks|sod>/.removed/``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.artifacts import read_blob, store_artifact
from adjudicator.catalogs import check_tool
from adjudicator.models import (
    MAX_EXCEPTION_DAYS,
    Artifact,
    Check,
    Control,
    ControlException,
    Framework,
    Mapping,
    PolicySync,
    Tenant,
    utcnow,
)
from adjudicator.policy_git import GitState
from adjudicator.policy_repo import (
    DEFAULT_FRESHNESS_DAYS,
    RULE_FOLDERS,
    SCHEMA,
    Change,
    PolicyProblem,
    Repo,
    diff,
    iso,
    sha256_text,
)

SYNC_SCHEMA: Final = "adjudicator-policy-sync/1"
MAX_SHOWN: Final = 500


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def tenant_for(session: Session, domain: str) -> Tenant:
    tenant = session.scalar(select(Tenant).where(Tenant.primary_domain.ilike(domain)))
    if tenant is None:
        raise PolicyProblem(
            f"No tenant with the domain {domain!r}. The repository's adjudicator-policy.toml "
            "names the tenant it's for."
        )
    return tenant


def exception_key(exc: ControlException) -> str:
    """The repository id, or a stable one for an exception made in the UI."""
    return exc.policy_key or f"UI-{exc.id.hex[:8].upper()}"


def _rule_dir(data_dir: Path, folder: str) -> Path:
    return data_dir / folder


def current(
    session: Session,
    tenant: Tenant,
    data_dir: Path,
    *,
    now: datetime,
    frameworks: list[str] | None = None,
) -> Repo:
    """Adjudicator's state as a policy document (what ``adj policy export`` writes).

    ``frameworks`` limits mappings to those frameworks (each present, even if empty);
    by default every framework with an approved mapping is included. Derived mappings
    (from crosswalks) aren't policy: they follow the approved ones.
    """
    mappings: dict[str, list[dict[str, str]]] = {f: [] for f in frameworks or []}
    rows = session.execute(
        select(Mapping, Control.ref, Framework.key)
        .join(Control, Control.id == Mapping.control_id)
        .join(Framework, Framework.id == Control.framework_id)
        .where(Mapping.status == "approved", Mapping.origin != "derived")
    ).all()
    for mapping, ref, key in rows:
        if frameworks is not None and key not in frameworks:
            continue
        mappings.setdefault(key, []).append(
            {
                "check": mapping.check_ref,
                "control": ref,
                "rationale": (mapping.rationale or "").strip(),
            }
        )
    for key in mappings:
        mappings[key].sort(key=lambda r: (r["check"], r["control"]))
    exceptions = []
    found = session.execute(
        select(ControlException, Control.ref, Framework.key)
        .join(Control, Control.id == ControlException.control_id)
        .join(Framework, Framework.id == Control.framework_id)
        .where(ControlException.tenant_id == tenant.id)
    ).all()
    for exc, ref, key in found:
        if _aware(exc.expires_at) <= now:
            continue
        exceptions.append(
            {
                "id": exception_key(exc),
                "framework": key,
                "control": ref,
                "owner": exc.owner_name,
                "starts": iso(exc.starts_at),
                "expires": iso(exc.expires_at),
                "justification": exc.justification,
            }
        )
    exceptions.sort(key=lambda r: r["id"])
    freshness: dict[str, dict[str, int]] = {}
    for ref, key, days in session.execute(
        select(Control.ref, Framework.key, Control.freshness_days)
        .join(Framework, Framework.id == Control.framework_id)
        .where(Control.freshness_days != DEFAULT_FRESHNESS_DAYS)
    ).all():
        freshness.setdefault(key, {})[ref] = days
    files: dict[str, str] = {}
    for folder in RULE_FOLDERS:
        base = _rule_dir(data_dir, folder)
        if base.is_dir():
            for path in sorted(base.glob("*.toml")):
                files[f"{folder}/{path.name}"] = path.read_text(encoding="utf-8")
    doc = {
        "schema": SCHEMA,
        "tenant": tenant.primary_domain.lower(),
        "mappings": dict(sorted(mappings.items())),
        "exceptions": exceptions,
        "freshness": {k: dict(sorted(v.items())) for k, v in sorted(freshness.items())},
        "files": {rel: sha256_text(text) for rel, text in sorted(files.items())},
    }
    return Repo(doc=doc, files=files)


# -------------------------------------------------------------------- plan


@dataclass
class Plan:
    tenant: Tenant
    desired: Repo
    current: Repo
    changes: list[Change]
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _controls(session: Session) -> dict[tuple[str, str], Control]:
    rows = session.execute(select(Control, Framework.key).join(Framework)).all()
    return {(key, control.ref): control for control, key in rows}


def _rule_problems(repo: Repo, catalog_dir: Path) -> list[str]:
    """Load the repository's checks and rules with the built-in ones; run check cases."""
    import tempfile

    from adjudicator.checks import CheckProblem, check_cases, load_checks
    from adjudicator.sod import RuleProblem, load_rules

    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in repo.files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        try:
            checks = load_checks([catalog_dir / "checks", root / "checks"])
        except CheckProblem as error:
            problems.append(f"Custom checks: {error}")
        else:
            problems += [f"Custom checks: {p}" for p in check_cases(checks)]
        try:
            load_rules([catalog_dir / "sod", root / "sod"])
        except RuleProblem as error:
            problems.append(f"Separation-of-duties rules: {error}")
    return problems


def custom_check_titles(repo: Repo, catalog_dir: Path) -> dict[str, str]:
    """``custom:<ID>`` → title for every check the repository or the catalog defines."""
    import tomllib

    titles: dict[str, str] = {}
    texts = [p.read_text(encoding="utf-8") for p in sorted((catalog_dir / "checks").glob("*.toml"))]
    texts += [t for rel, t in repo.files.items() if rel.startswith("checks/")]
    for text in texts:
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            continue
        for row in data.get("check", []) if isinstance(data.get("check"), list) else []:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                titles[f"custom:{row['id']}"] = str(row.get("title") or row["id"])
    return titles


def plan(
    session: Session, repo: Repo, *, data_dir: Path, catalog_dir: Path, now: datetime | None = None
) -> Plan:
    at = _aware(now or utcnow())
    tenant = tenant_for(session, repo.doc["tenant"])
    notes: list[str] = []
    live = []
    for row in repo.doc["exceptions"]:
        if datetime.fromisoformat(row["expires"].replace("Z", "+00:00")) <= at:
            notes.append(f"Exception {row['id']} expired on {row['expires'][:10]}; ignored.")
        else:
            live.append(row)
    desired = Repo(doc={**repo.doc, "exceptions": live}, files=repo.files)
    have = current(session, tenant, data_dir, now=at, frameworks=sorted(desired.doc["mappings"]))
    problems: list[str] = []
    controls = _controls(session)
    known_checks = set(session.scalars(select(Check.check_ref)))
    definable = custom_check_titles(repo, catalog_dir)
    frameworks = {key for key, _ in controls}
    for framework, rows in desired.doc["mappings"].items():
        if framework not in frameworks:
            problems.append(f"mappings/{framework}.toml: no framework {framework!r} is loaded.")
            continue
        for row in rows:
            if (framework, row["control"]) not in controls:
                problems.append(
                    f"mappings/{framework}.toml: {framework} has no control {row['control']}."
                )
            if row["check"] not in known_checks and row["check"] not in definable:
                problems.append(
                    f"mappings/{framework}.toml: no check {row['check']} is known yet. Import a "
                    "run that includes it, then plan again."
                )
            if not row["rationale"]:
                problems.append(
                    f"mappings/{framework}.toml: {row['check']} → {row['control']} needs a "
                    "rationale (one line on why it's evidence)."
                )
    for row in live:
        where = f"exceptions.toml, {row['id']}"
        if (row["framework"], row["control"]) not in controls:
            problems.append(f"{where}: {row['framework']} has no control {row['control']}.")
        starts = datetime.fromisoformat(row["starts"].replace("Z", "+00:00"))
        expires = datetime.fromisoformat(row["expires"].replace("Z", "+00:00"))
        if expires - starts > timedelta(days=MAX_EXCEPTION_DAYS):
            problems.append(f"{where}: an exception can last at most {MAX_EXCEPTION_DAYS} days.")
    for framework, table in desired.doc["freshness"].items():
        for ref in table:
            if (framework, ref) not in controls:
                problems.append(f"freshness.toml: {framework} has no control {ref}.")
    problems += _rule_problems(repo, catalog_dir)
    return Plan(
        tenant=tenant,
        desired=desired,
        current=have,
        changes=diff(have.doc, desired.doc),
        problems=problems,
        notes=notes,
    )


# -------------------------------------------------------------------- sync


@dataclass
class SyncResult:
    sync: PolicySync | None
    changes: list[Change]
    notes: list[str]


def _ledger_mapping(
    session: Session,
    mapping: Mapping,
    framework: str,
    ref: str,
    *,
    decision: str,
    previous: str | None,
    actor: str,
    data_dir: Path,
    commit: str,
) -> None:
    ledger.append(
        session,
        entry_type="mapping.decided",
        actor=actor,
        data_dir=data_dir,
        payload={
            "mappingId": str(mapping.id),
            "checkRef": mapping.check_ref,
            "framework": framework,
            "controlRef": ref,
            "origin": mapping.origin,
            "decision": decision,
            "previousStatus": previous,
            "status": mapping.status,
            "policyCommit": commit,
        },
    )


def _apply_mappings(
    session: Session,
    plan_: Plan,
    *,
    actor: str,
    data_dir: Path,
    catalog_dir: Path,
    commit: str,
    at: datetime,
) -> None:
    controls = _controls(session)
    titles = custom_check_titles(plan_.desired, catalog_dir)
    note = f"Policy repository commit {commit[:12]}"
    for change in plan_.changes:
        if change.area != "mapping":
            continue
        framework, rest = change.key.split(":", 1)
        check_ref, ref = rest.rsplit(":", 1)
        control = controls[(framework, ref)]
        mapping = session.scalar(
            select(Mapping).where(Mapping.check_ref == check_ref, Mapping.control_id == control.id)
        )
        wanted = next(
            (
                r
                for r in plan_.desired.doc["mappings"].get(framework, [])
                if r["check"] == check_ref and r["control"] == ref
            ),
            None,
        )
        if change.action == "remove":
            if mapping is None:
                continue
            previous = mapping.status
            mapping.status = "rejected"
            mapping.decided_at, mapping.decided_by = at, actor
            mapping.decision_note = f"{note}: not in the repository."
            _ledger_mapping(
                session,
                mapping,
                framework,
                ref,
                decision="reject",
                previous=previous,
                actor=actor,
                data_dir=data_dir,
                commit=commit,
            )
            continue
        if wanted is None:
            continue
        if mapping is None:
            if session.get(Check, check_ref) is None:
                session.add(
                    Check(
                        check_ref=check_ref,
                        tool=check_tool(check_ref),
                        title=titles.get(check_ref, check_ref),
                    )
                )
                session.flush()
            mapping = Mapping(
                check_ref=check_ref,
                control_id=control.id,
                origin="owner",
                status="approved",
                rationale=wanted["rationale"],
                created_at=at,
                decided_at=at,
                decided_by=actor,
                decision_note=note,
            )
            session.add(mapping)
            session.flush()
            _ledger_mapping(
                session,
                mapping,
                framework,
                ref,
                decision="approve",
                previous=None,
                actor=actor,
                data_dir=data_dir,
                commit=commit,
            )
            continue
        previous = mapping.status
        mapping.rationale = wanted["rationale"]
        if previous != "approved":
            mapping.status = "approved"
            mapping.decided_at, mapping.decided_by, mapping.decision_note = at, actor, note
            _ledger_mapping(
                session,
                mapping,
                framework,
                ref,
                decision="approve",
                previous=previous,
                actor=actor,
                data_dir=data_dir,
                commit=commit,
            )


def _apply_exceptions(
    session: Session, plan_: Plan, *, actor: str, data_dir: Path, at: datetime
) -> None:
    from adjudicator.dockets import create_exception, end_exception

    controls = _controls(session)
    frameworks = {f.key: f for f in session.scalars(select(Framework))}
    by_key = {
        exception_key(e): e
        for e in session.scalars(
            select(ControlException).where(ControlException.tenant_id == plan_.tenant.id)
        )
        if _aware(e.expires_at) > at
    }
    wanted = {r["id"]: r for r in plan_.desired.doc["exceptions"]}
    for change in plan_.changes:
        if change.area != "exception":
            continue
        if change.action in ("remove", "change") and change.key in by_key:
            end_exception(
                session,
                by_key[change.key],
                reason="Not in the policy repository."
                if change.action == "remove"
                else "Replaced from the policy repository.",
                actor=actor,
                data_dir=data_dir,
                now=at,
            )
        if change.action in ("add", "change"):
            row = wanted[change.key]
            create_exception(
                session,
                tenant=plan_.tenant,
                framework=frameworks[row["framework"]],
                control=controls[(row["framework"], row["control"])],
                justification=row["justification"],
                owner_name=row["owner"],
                starts_at=datetime.fromisoformat(row["starts"].replace("Z", "+00:00")),
                expires_at=datetime.fromisoformat(row["expires"].replace("Z", "+00:00")),
                now=at,
                actor=actor,
                data_dir=data_dir,
                policy_key=row["id"],
                commit=False,
            )


def _apply_freshness(session: Session, plan_: Plan) -> None:
    controls = _controls(session)
    for change in plan_.changes:
        if change.area == "freshness":
            framework, ref = change.key.split(":", 1)
            days = (
                plan_.desired.doc["freshness"].get(framework, {}).get(ref, DEFAULT_FRESHNESS_DAYS)
            )
            controls[(framework, ref)].freshness_days = days


def _apply_files(plan_: Plan, *, data_dir: Path, at: datetime) -> None:
    stamp = at.strftime("%Y%m%dT%H%M%SZ")
    for change in plan_.changes:
        if change.area != "file":
            continue
        target = data_dir / change.key
        if change.action == "remove":
            aside = target.parent / ".removed" / f"{target.stem}.{stamp}.toml"
            aside.parent.mkdir(parents=True, exist_ok=True)
            target.replace(aside)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(plan_.desired.files[change.key], encoding="utf-8", newline="\n")


def sync(
    session: Session,
    repo: Repo,
    git: GitState,
    *,
    data_dir: Path,
    catalog_dir: Path,
    actor: str | None = None,
    now: datetime | None = None,
) -> SyncResult:
    """Apply ``repo`` (at ``git.head``) in one transaction and ledger it with the commit."""
    if git.dirty:
        raise PolicyProblem(
            "The repository has uncommitted changes. Commit them first: the ledger records the "
            "commit that was applied, so it has to describe exactly what was applied."
        )
    at = _aware(now or utcnow())
    plan_ = plan(session, repo, data_dir=data_dir, catalog_dir=catalog_dir, now=at)
    if plan_.problems:
        raise PolicyProblem("Fix these first:\n" + "\n".join(f"- {p}" for p in plan_.problems))
    previous = latest(session, plan_.tenant)
    if previous is not None and previous.commit_sha == git.head.sha and not plan_.changes:
        return SyncResult(
            sync=None, changes=[], notes=[*plan_.notes, "Already synced at this commit."]
        )
    who = actor or f"policy:{git.head.sha[:12]}"
    _apply_mappings(
        session,
        plan_,
        actor=who,
        data_dir=data_dir,
        catalog_dir=catalog_dir,
        commit=git.head.sha,
        at=at,
    )
    _apply_exceptions(session, plan_, actor=who, data_dir=data_dir, at=at)
    _apply_freshness(session, plan_)
    session.flush()
    record = {
        "schema": SYNC_SCHEMA,
        "commit": git.head.as_dict(),
        "commits": [c.as_dict() for c in git.commits],
        "changes": [c.text for c in plan_.changes],
        "applied": plan_.desired.doc,
        "files": plan_.desired.files,
    }
    data = json.dumps(record, sort_keys=True, ensure_ascii=False, indent=1).encode("utf-8")
    artifact = store_artifact(session, data_dir, data, "application/json")
    row = PolicySync(
        tenant_id=plan_.tenant.id,
        synced_at=at,
        commit_sha=git.head.sha,
        author=git.head.author[:200],
        committed_at=git.head.committed_at,
        change_count=len(plan_.changes),
        artifact_sha256=artifact.sha256,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    ledger.append(
        session,
        entry_type="policy.synced",
        tenant_id=plan_.tenant.id,
        actor=who,
        data_dir=data_dir,
        payload={
            "policySyncId": str(row.id),
            "commit": git.head.sha,
            "author": git.head.author,
            "committedAt": git.head.committed_at,
            "commitsSincePreviousSync": len(git.commits),
            "changeCount": len(plan_.changes),
            "recordSha256": artifact.sha256,
        },
    )
    session.commit()
    _apply_files(plan_, data_dir=data_dir, at=at)
    if any(c.area == "mapping" for c in plan_.changes):
        from adjudicator.frameworks import _rederive

        _rederive(session, data_dir=data_dir, actor=who)
    return SyncResult(sync=row, changes=plan_.changes, notes=plan_.notes)


# ------------------------------------------------------------------- drift


def syncs(session: Session, tenant: Tenant) -> list[PolicySync]:
    return list(
        session.scalars(
            select(PolicySync)
            .where(PolicySync.tenant_id == tenant.id)
            .order_by(PolicySync.synced_at.desc(), PolicySync.created_at.desc())
        )
    )


def latest(session: Session, tenant: Tenant) -> PolicySync | None:
    found = syncs(session, tenant)
    return found[0] if found else None


def record(session: Session, data_dir: Path, row: PolicySync) -> dict[str, Any]:
    artifact = session.get(Artifact, row.artifact_sha256)
    if artifact is None:
        raise LookupError("The sync's stored record is missing.")
    data: dict[str, Any] = json.loads(read_blob(data_dir, artifact))
    return data


_DRIFT: Final = {
    ("mapping", "add"): "approved in Adjudicator but not in the repository",
    ("mapping", "remove"): "in the repository but no longer approved in Adjudicator",
    ("mapping", "change"): "rationale changed in Adjudicator",
    ("exception", "add"): "added in Adjudicator, not in the repository",
    ("exception", "remove"): "in the repository but ended or missing in Adjudicator",
    ("exception", "change"): "changed in Adjudicator",
    ("file", "add"): "added outside the repository",
    ("file", "remove"): "removed outside the repository",
    ("file", "change"): "changed outside the repository",
}


def drift_lines(applied: dict[str, Any], now_doc: dict[str, Any], at: datetime) -> list[str]:
    """Plain-English differences between what was applied and what Adjudicator holds now.

    Exceptions that have expired since the sync are not drift.
    """
    live = [
        r
        for r in applied["exceptions"]
        if datetime.fromisoformat(r["expires"].replace("Z", "+00:00")) > at
    ]
    base = {**applied, "exceptions": live}
    lines = []
    for change in diff(base, now_doc):
        subject = change.text.split(": ", 1)[0]
        if change.area == "freshness":
            framework, ref = change.key.split(":", 1)
            want = base["freshness"].get(framework, {}).get(ref, DEFAULT_FRESHNESS_DAYS)
            have = now_doc["freshness"].get(framework, {}).get(ref, DEFAULT_FRESHNESS_DAYS)
            lines.append(f"{subject}: {have} days in Adjudicator, {want} in the repository.")
        else:
            lines.append(f"{subject}: {_DRIFT[(change.area, change.action)]}.")
    return lines


def drift(
    session: Session, tenant: Tenant, data_dir: Path, *, now: datetime | None = None
) -> list[str] | None:
    """Drift from the latest sync, or None when the tenant has never synced."""
    row = latest(session, tenant)
    if row is None:
        return None
    at = _aware(now or utcnow())
    applied = record(session, data_dir, row)["applied"]
    have = current(session, tenant, data_dir, now=at, frameworks=sorted(applied["mappings"]))
    return drift_lines(applied, have.doc, at)


def view(
    session: Session, tenant: Tenant, data_dir: Path, *, now: datetime | None = None
) -> dict[str, Any]:
    rows = syncs(session, tenant)
    history = []
    for row in rows[:20]:
        data = record(session, data_dir, row)
        history.append(
            {
                "id": str(row.id),
                "syncedAt": _aware(row.synced_at).isoformat(),
                "commit": row.commit_sha,
                "author": row.author,
                "committedAt": row.committed_at,
                "changes": data["changes"][:MAX_SHOWN],
                "commits": data["commits"][:MAX_SHOWN],
            }
        )
    return {
        "managed": bool(rows),
        "syncs": history,
        "drift": drift(session, tenant, data_dir, now=now) or [],
    }


def period_view(
    session: Session,
    tenant: Tenant,
    data_dir: Path,
    *,
    start: datetime,
    end: datetime,
    now: datetime,
) -> dict[str, Any] | None:
    """For writs: the syncs in the period, each with its commits and changes, and drift now."""
    rows = [r for r in syncs(session, tenant) if start <= _aware(r.synced_at) <= end]
    if not rows and latest(session, tenant) is None:
        return None
    return {
        "schema": "adjudicator.policy-repository/1",
        "note": (
            "Configuration that decides statuses (mappings, exceptions, freshness windows, "
            "custom checks, separation-of-duties rules) is kept in a reviewed Git repository. "
            "Each sync below is ledgered with the commit it applied."
        ),
        "syncs": [
            {
                "syncedAt": _aware(r.synced_at).isoformat(),
                "commit": r.commit_sha,
                "author": r.author,
                "committedAt": r.committed_at,
                "changes": (data := record(session, data_dir, r))["changes"],
                "commits": data["commits"],
            }
            for r in reversed(rows)
        ],
        "driftAtExport": drift(session, tenant, data_dir, now=now) or [],
    }
