"""Demo seeding for the fictional Harbourline Dental Group tenant.

Dry run by default: ``adj demo seed`` says what it would do and
``adj demo seed --apply`` does it. Seeding is idempotent, because each import is
keyed by the file's SHA-256. The fixture story is in ``fixtures/harbourline``
(see ``fixtures/README.md``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.config import ROOT_DIR, get_settings
from adjudicator.database import get_session_factory
from adjudicator.importer import import_run, record_tenant_created
from adjudicator.models import ControlException, Ruling, Tenant

FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline"
IDENTITY_FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline-identity"
REQUESTS_FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline-requests"
TCM_FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline-tcm"
CA_FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline-ca"
DOCUMENTS_FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline-documents"
POLICY_FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline-policy"
POSTURE_FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline-posture"
# The portfolio's other fictional tenants (v2 M4), each with its own story.json.
PORTFOLIO_FIXTURE_DIRS = (ROOT_DIR / "fixtures" / "larchmont", ROOT_DIR / "fixtures" / "ostrander")
ACTOR = "demo seed"
# Maester checks that get example suggestions against CISA SCuBA, so the mapping
# review queue isn't empty in the demo. They come from the offline keyword
# provider, never a real model, and are labelled as such.
DEMO_SUGGESTION_CHECKS = (
    "maester:MT.1007",
    "maester:MT.1009",
    "maester:MT.1032",
    "maester:MT.1052",
)
DEMO_SUGGESTION_FRAMEWORK = "cisa-scuba"


@dataclass(frozen=True)
class SeedReport:
    tenant: str
    imported: int
    already_present: int


def load_story(fixture_dir: Path = FIXTURE_DIR) -> dict[str, Any]:
    path = fixture_dir / "story.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"The demo fixtures are missing ({path}). Run: python scripts/fixtures/generate.py"
        )
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def ensure_demo_tenant(session: Session, story: dict[str, Any], data_dir: Path) -> Tenant:
    info = story["tenant"]
    tenant = session.scalar(select(Tenant).where(Tenant.tenant_guid == info["tenant_guid"]))
    if tenant is None:
        tenant = Tenant(
            display_name=info["display_name"],
            tenant_guid=info["tenant_guid"],
            primary_domain=info["primary_domain"],
            is_demo=True,
        )
        session.add(tenant)
        session.flush()
        record_tenant_created(session, tenant, actor=ACTOR, data_dir=data_dir)
        session.commit()
    return tenant


def seed(session: Session, data_dir: Path, fixture_dir: Path = FIXTURE_DIR) -> SeedReport:
    story = load_story(fixture_dir)
    tenant = ensure_demo_tenant(session, story, data_dir)
    imported = present = 0
    for entry in story["files"]:
        data = (fixture_dir / entry["path"]).read_bytes()
        outcome = import_run(
            session,
            tool=entry["tool"],
            data=data,
            data_dir=data_dir,
            tenant_id=tenant.id,
            demo=True,
            actor=ACTOR,
        )
        if outcome.created:
            imported += 1
        else:
            present += 1
    return SeedReport(tenant=tenant.display_name, imported=imported, already_present=present)


def seed_portfolio(
    session: Session, data_dir: Path, fixture_dirs: tuple[Path, ...] = PORTFOLIO_FIXTURE_DIRS
) -> list[SeedReport]:
    """The other fictional tenants: Larchmont Legal and Ostrander Precision. Idempotent."""
    reports = []
    for fixture_dir in fixture_dirs:
        if (fixture_dir / "story.json").is_file():
            reports.append(seed(session, data_dir, fixture_dir))
    return reports


def seed_timestamp(session: Session, data_dir: Path) -> Any:
    """Timestamp the latest checkpoint with the fictional in-process demo TSA."""
    from adjudicator import demo_tsa, timestamping

    tsa = demo_tsa.load_or_create(data_dir)
    return timestamping.timestamp(
        session,
        data_dir=data_dir,
        actor=ACTOR,
        respond=tsa.respond,
        roots=[tsa.root],
        tsa_url="in-process demo TSA (fictional)",
    )


def seed_suggestions(session: Session) -> int:
    """Pending example suggestions from the offline provider. Idempotent."""
    from adjudicator.ai_providers import OfflineProvider
    from adjudicator.frameworks import store_suggestions
    from adjudicator.mapping_suggestions import CheckSource, ControlSource, suggest
    from adjudicator.models import Check, Control, Framework

    framework = session.scalar(select(Framework).where(Framework.key == DEMO_SUGGESTION_FRAMEWORK))
    if framework is None:
        return 0
    controls = [
        ControlSource(ref=c.ref, text=c.text)
        for c in session.scalars(
            select(Control).where(Control.framework_id == framework.id).order_by(Control.position)
        )
        if c.text
    ]
    provider = OfflineProvider()
    created = 0
    for check_ref in DEMO_SUGGESTION_CHECKS:
        check = session.get(Check, check_ref)
        if check is None:
            continue
        suggestions = suggest(
            provider,
            check=CheckSource(check_ref=check.check_ref, title=check.title),
            framework_name=framework.name,
            controls=controls,
            consent=True,
        )
        stored = store_suggestions(
            session,
            check_ref=check_ref,
            framework_key=framework.key,
            suggestions=suggestions,
            suggested_by=f"{provider.name}:{provider.model} (demo)",
        )
        created += len(stored.created)
    return created


def seed_exceptions(session: Session, data_dir: Path, fixture_dir: Path = FIXTURE_DIR) -> int:
    """Record the story's exceptions as they were made at the time (idempotent)."""
    from adjudicator.dockets import create_exception, get_control, get_framework

    story = load_story(fixture_dir)
    tenant = ensure_demo_tenant(session, story, data_dir)
    created = 0
    for entry in story.get("exceptions", []):
        framework = get_framework(session, entry["framework"])
        control = get_control(session, framework, entry["control"])
        starts = datetime.fromisoformat(entry["starts"]).replace(tzinfo=UTC)
        expires = datetime.fromisoformat(entry["expires"]).replace(tzinfo=UTC)
        exists = session.scalar(
            select(ControlException).where(
                ControlException.tenant_id == tenant.id,
                ControlException.control_id == control.id,
                ControlException.starts_at == starts,
            )
        )
        if exists is not None:
            continue
        create_exception(
            session,
            tenant=tenant,
            framework=framework,
            control=control,
            justification=entry["justification"],
            owner_name=entry["owner_name"],
            starts_at=starts,
            expires_at=expires,
            now=starts,
            actor=ACTOR,
            data_dir=data_dir,
        )
        created += 1
    return created


def seed_rulings(session: Session, data_dir: Path, fixture_dir: Path = FIXTURE_DIR) -> int:
    """Record the story's rulings (attestations) at the time they were made (idempotent)."""
    from adjudicator.dockets import get_control, get_framework, record_ruling

    story = load_story(fixture_dir)
    tenant = ensure_demo_tenant(session, story, data_dir)
    created = 0
    for entry in story.get("rulings", []):
        framework = get_framework(session, entry["framework"])
        control = get_control(session, framework, entry["control"])
        when = datetime.fromisoformat(entry["at"]).replace(tzinfo=UTC)
        exists = session.scalar(
            select(Ruling).where(
                Ruling.tenant_id == tenant.id,
                Ruling.control_id == control.id,
                Ruling.created_at == when,
            )
        )
        if exists is not None:
            continue
        record_ruling(
            session,
            tenant=tenant,
            framework=framework,
            control=control,
            decision=entry["decision"],
            note=entry["note"],
            freshness_days=entry["freshness_days"],
            actor=ACTOR,
            data_dir=data_dir,
            now=when,
        )
        created += 1
    return created


def seed_identity(
    session: Session,
    data_dir: Path,
    fixture_dir: Path = FIXTURE_DIR,
    identity_dir: Path = IDENTITY_FIXTURE_DIR,
) -> int:
    """Replay the recorded (fictional) Graph responses through the real collector."""
    from adjudicator.graph_client import GraphClient
    from adjudicator.graph_replay import load_recording, replay_transport
    from adjudicator.identity_collect import collect, fixed_clock
    from adjudicator.identity_store import store_snapshot

    story_path = identity_dir / "story.json"
    if not story_path.is_file():
        return 0
    identity_story = json.loads(story_path.read_text(encoding="utf-8"))
    tenant = ensure_demo_tenant(session, load_story(fixture_dir), data_dir)
    created = 0
    for entry in identity_story["snapshots"]:
        recording = load_recording(identity_dir / entry["path"])
        taken_at = datetime.fromisoformat(recording["takenAt"].replace("Z", "+00:00"))
        transport = replay_transport(recording)
        with GraphClient(lambda: "demo", transport=transport, sleep=lambda _s: None) as client:
            raw = collect(client, tenant_guid=str(tenant.tenant_guid), clock=fixed_clock(taken_at))
        outcome = store_snapshot(session, tenant=tenant, raw=raw, data_dir=data_dir, actor=ACTOR)
        created += int(outcome.created)
    return created


def seed_ca(session: Session, data_dir: Path, ca_dir: Path = CA_FIXTURE_DIR) -> int:
    """The fictional Conditional Access collections (v5 M1): the MFA policy off on 1 October."""
    from adjudicator.ca_store import store

    if not ca_dir.is_dir():
        return 0
    tenant = ensure_demo_tenant(session, load_story(FIXTURE_DIR), data_dir)
    created = 0
    for path in sorted(ca_dir.glob("ca-day-*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        _snapshot, new = store(session, tenant=tenant, raw=raw, data_dir=data_dir, actor=ACTOR)
        created += int(new)
    return created


def seed_documents(
    session: Session, data_dir: Path, fixture_dir: Path = DOCUMENTS_FIXTURE_DIR
) -> int:
    """The demo's policy documents (v5 M4), each review recorded when it happened."""
    from adjudicator.documents import parse_cadence
    from adjudicator.documents_store import record_review, register
    from adjudicator.models import PolicyDocument
    from adjudicator.policy_store import tenant_for

    story = json.loads((fixture_dir / "documents.json").read_text(encoding="utf-8"))
    tenant = tenant_for(session, "harbourline.example")
    added = 0
    for entry in story["documents"]:
        if session.scalar(
            select(PolicyDocument.id).where(
                PolicyDocument.tenant_id == tenant.id, PolicyDocument.title == entry["title"]
            )
        ):
            continue
        first, *later = entry["reviews"]
        when = datetime.fromisoformat(first["at"].replace("Z", "+00:00"))
        document = register(
            session,
            tenant=tenant,
            title=entry["title"],
            owner=entry["owner"],
            location=entry["location"],
            review_every_days=parse_cadence(entry["review_every"]),
            controls=[(f, r) for f, r in entry["controls"]],
            last_reviewed_at=when,
            version=first["version"],
            reviewer=first["reviewer"],
            actor=ACTOR,
            data_dir=data_dir,
            now=when,
        )
        for review in later:
            at = datetime.fromisoformat(review["at"].replace("Z", "+00:00"))
            record_review(
                session,
                document,
                reviewer=review["reviewer"],
                version=review["version"],
                note=review["note"],
                reviewed_at=at,
                actor=ACTOR,
                data_dir=data_dir,
                now=at,
            )
        added += 1
    return added


def _fictional_sha(text: str) -> str:
    import hashlib

    return hashlib.sha1(f"fictional commit: {text}".encode(), usedforsecurity=False).hexdigest()


def seed_policy(session: Session, data_dir: Path, fixture_dir: Path = POLICY_FIXTURE_DIR) -> int:
    """The policy repository's story (v5 M3): two syncs, then a change made in the UI.

    The repository is fictional and has no Git history on disk: the commits come from the
    story, and each sync is applied through the same code as `adj policy sync`.
    """
    import copy

    from adjudicator.config import get_settings
    from adjudicator.dockets import create_exception, get_control, get_framework
    from adjudicator.policy_git import GitState
    from adjudicator.policy_repo import Repo, sha256_text
    from adjudicator.policy_store import current, latest, sync, tenant_for

    story = json.loads((fixture_dir / "story.json").read_text(encoding="utf-8"))
    tenant = tenant_for(session, "harbourline.example")
    if latest(session, tenant) is not None:
        return 0
    catalog_dir = get_settings().catalog_dir
    repo: Repo | None = None
    applied = 0
    for entry in story["syncs"]:
        at = datetime.fromisoformat(entry["at"].replace("Z", "+00:00"))
        if repo is None:
            repo = current(session, tenant, data_dir, now=at)
        doc = copy.deepcopy(repo.doc)
        files = dict(repo.files)
        edits = entry["edits"]
        if edits.get("end_ui_exceptions"):
            doc["exceptions"] = [r for r in doc["exceptions"] if not r["id"].startswith("UI-")]
        doc["exceptions"] = sorted(
            doc["exceptions"] + edits.get("exceptions", []), key=lambda r: r["id"]
        )
        for framework, table in edits.get("freshness", {}).items():
            doc["freshness"].setdefault(framework, {}).update(table)
        for row in edits.get("mappings", []):
            rows = doc["mappings"].setdefault(row["framework"], [])
            rows.append({k: row[k] for k in ("check", "control", "rationale")})
            rows.sort(key=lambda r: (r["check"], r["control"]))
        for rel in edits.get("files", []):
            files[rel] = (fixture_dir / rel).read_text(encoding="utf-8")
        doc["files"] = {rel: sha256_text(text) for rel, text in sorted(files.items())}
        repo = Repo(doc=doc, files=files)
        commits = [{**c, "sha": _fictional_sha(c["subject"])} for c in entry["commits"]]
        git = GitState.of(commits[0], commits)
        sync(session, repo, git, data_dir=data_dir, catalog_dir=catalog_dir, now=at)
        applied += 1
    ui = story["ui_exception"]
    at = datetime.fromisoformat(ui["at"].replace("Z", "+00:00"))
    framework = get_framework(session, ui["framework"])
    create_exception(
        session,
        tenant=tenant,
        framework=framework,
        control=get_control(session, framework, ui["control"]),
        justification=ui["justification"],
        owner_name=ui["owner_name"],
        starts_at=datetime.fromisoformat(ui["starts"].replace("Z", "+00:00")),
        expires_at=datetime.fromisoformat(ui["expires"].replace("Z", "+00:00")),
        now=at,
        actor=ACTOR,
        data_dir=data_dir,
    )
    return applied


def seed_posture(session: Session, data_dir: Path, posture_dir: Path = POSTURE_FIXTURE_DIR) -> int:
    """Fictional authentication-methods snapshots and Secure Score days (v5 M2)."""
    from adjudicator.posture_store import record_scores, store_auth_methods

    if not posture_dir.is_dir():
        return 0
    tenant = ensure_demo_tenant(session, load_story(FIXTURE_DIR), data_dir)
    stored = 0
    for path in sorted(posture_dir.glob("auth-methods-day-*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        stored += int(
            store_auth_methods(session, tenant=tenant, raw=raw, data_dir=data_dir, actor=ACTOR)[1]
        )
    for path in sorted(posture_dir.glob("securescore-day-*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        stored += record_scores(session, tenant=tenant, raw=raw, data_dir=data_dir, actor=ACTOR)
    return stored


def seed_tcm(
    session: Session,
    data_dir: Path,
    fixture_dir: Path = FIXTURE_DIR,
    tcm_dir: Path = TCM_FIXTURE_DIR,
) -> int:
    """Import the fictional Microsoft TCM collections, oldest first. Idempotent."""
    if not tcm_dir.is_dir():
        return 0
    tenant = ensure_demo_tenant(session, load_story(fixture_dir), data_dir)
    created = 0
    for path in sorted(tcm_dir.glob("tcm-day-*.json")):
        outcome = import_run(
            session,
            tool="tcm",
            data=path.read_bytes(),
            data_dir=data_dir,
            tenant_id=tenant.id,
            demo=True,
            actor=ACTOR,
        )
        created += int(outcome.created)
    return created


# The demo access review: started on the day-45 snapshot, finished five days later.
DEMO_CAMPAIGN = "Autumn access review"
DEMO_CAMPAIGN_START = datetime(2026, 10, 15, 9, 0, tzinfo=UTC)
DEMO_CAMPAIGN_DUE = datetime(2026, 10, 31, 17, 0, tzinfo=UTC)
DEMO_CAMPAIGN_DONE = datetime(2026, 10, 20, 16, 0, tzinfo=UTC)
# The referrals guest the practice manager knows is leaving: revoked in the
# review, removed on day 75, so the day-88 snapshot verifies that revocation.
DEMO_LEAVING_GUEST = "Ida Brennan (ortho-referrals)"
DEMO_LEAVING_REASON = (
    "Referrals now go through the new portal; this guest no longer needs the group."
)
DEMO_REVIEWERS = {
    "privileged_roles": "IT lead",
    "guests": "Practice manager",
    "app_permissions": "IT lead",
    "groups": "Reception lead",
}
DEMO_KEEP = {
    "privileged_roles": "Needed for this person's IT duties; confirmed with the practice manager.",
    "app_permissions": "Used by a live integration with a named owner.",
}


def _revoke_reason(item: Any, leaving: frozenset[str] = frozenset()) -> str | None:
    """Why the demo reviewers revoke an item, from its recommendations."""
    if item.principal_object_id in leaving:
        return DEMO_LEAVING_REASON
    codes = {r["code"] for r in item.recommendations or []}
    if "disabled_role_holder" in codes:
        return "Left the IT team in June; the account is disabled and needs no role."
    if "guest_unrecognised_domain" in codes:
        return "The imaging vendor contract ended; this guest should go."
    if "guest_inactive" in codes:
        return "No sign-in for months and no current project."
    if "app_privileged_no_owner" in codes:
        return "Nobody owns the old backup agent; remove its write access."
    return None


# Seconds between the demo reviewers' decisions, cycled: deterministic, roughly human.
DEMO_PACE = (42, 75, 38, 96, 55, 64, 81, 47, 120, 58)


def seed_access_review(
    session: Session, data_dir: Path, identity_dir: Path = IDENTITY_FIXTURE_DIR
) -> int:
    """Settings and one completed access review on the day-45 snapshot. Idempotent."""
    import csv
    import io

    from adjudicator.access_review import Scope
    from adjudicator.campaigns import (
        complete,
        create_campaign,
        decide,
        export_sheet,
        import_sheet,
        update_settings,
    )
    from adjudicator.models import IdentitySnapshot, Principal, ReviewCampaign
    from adjudicator.redaction import token

    story_path = identity_dir / "story.json"
    if not story_path.is_file():
        return 0
    # The same tenant the other seeds use, found by GUID: an upload before seeding
    # may already have created it without the demo flag.
    tenant = ensure_demo_tenant(session, load_story(FIXTURE_DIR), data_dir)
    if session.scalar(select(ReviewCampaign).where(ReviewCampaign.tenant_id == tenant.id)):
        return 0
    snapshots = list(
        session.scalars(
            select(IdentitySnapshot)
            .where(IdentitySnapshot.tenant_id == tenant.id)
            .order_by(IdentitySnapshot.taken_at)
        )
    )
    day45 = next((s for s in snapshots if s.taken_at.date().isoformat() == "2026-10-15"), None)
    if day45 is None:
        return 0
    story = json.loads(story_path.read_text(encoding="utf-8"))
    salt = tenant.redaction_salt
    principals = list(session.scalars(select(Principal).where(Principal.snapshot_id == day45.id)))
    upn_tokens = {token("user", upn, salt) for upn in story["breakGlass"]}
    break_glass = [
        token("id", p.object_id, salt) for p in principals if p.upn_redacted in upn_tokens
    ]
    update_settings(
        session,
        tenant=tenant,
        partner_domains=story["partnerDomains"],
        break_glass_keys=break_glass,
        global_admin_limit=4,
        actor=ACTOR,
        data_dir=data_dir,
    )
    reception = next(
        (r for r in _resources(session, day45.id) if r.display_name == "Reception"), None
    )
    scope = Scope(
        frozenset({"privileged_roles", "guests", "app_permissions", "groups"}),
        frozenset({reception.resource_key}) if reception else frozenset(),
    )
    campaign = create_campaign(
        session,
        tenant=tenant,
        name=DEMO_CAMPAIGN,
        scope=scope,
        reviewers=DEMO_REVIEWERS,
        due_at=DEMO_CAMPAIGN_DUE,
        actor=ACTOR,
        data_dir=data_dir,
        now=DEMO_CAMPAIGN_START,
        snapshot=day45,
    )

    # The practice manager reviews guests offline: export, fill in, import.
    data, _name, _media = export_sheet(
        session,
        tenant=tenant,
        campaign=campaign,
        reviewer="Practice manager",
        fmt="csv",
        actor=ACTOR,
        data_dir=data_dir,
    )
    by_id = {str(i.id): i for i in campaign.items}
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")))
    rows = list(reader)
    header = rows[0]
    item_col, decision_col, why_col = (
        header.index("Item ID"),
        header.index("Decision"),
        header.index("Justification"),
    )
    leaving = _object_ids_named(session, data_dir, day45, DEMO_LEAVING_GUEST)
    for row in rows[1:]:
        reason = _revoke_reason(by_id[row[item_col]], leaving)
        row[decision_col] = "revoke" if reason else "keep"
        row[why_col] = reason or "Current partner; still working with us."
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(rows)
    import_sheet(
        session,
        tenant=tenant,
        campaign=campaign,
        data=("﻿" + out.getvalue()).encode("utf-8"),
        filename="practice-manager.csv",
        actor=ACTOR,
        data_dir=data_dir,
        now=datetime(2026, 10, 17, 11, 0, tzinfo=UTC),
    )

    # Everyone else decides in the app, one by one, taking a minute or so over each
    # (review-quality evidence reads the pace from the ledger, so it must look human).
    decided_at = datetime(2026, 10, 16, 10, 0, tzinfo=UTC)
    for n, item in enumerate(i for i in campaign.items if i.decision is None):
        decided_at += timedelta(seconds=DEMO_PACE[n % len(DEMO_PACE)])
        reason = _revoke_reason(item)
        decision = "revoke" if reason else "keep"
        why = reason or (DEMO_KEEP.get(item.item_group) if item.privileged else None)
        if decision == "keep" and item.privileged and not why:
            why = "Still needed; confirmed with the reviewer."
        decide(
            session,
            tenant=tenant,
            campaign=campaign,
            item_ids=[item.id],
            decision=decision,
            justification=why,
            actor=item.reviewer_label,
            data_dir=data_dir,
            now=decided_at,
        )
    complete(
        session,
        tenant=tenant,
        campaign=campaign,
        actor=ACTOR,
        data_dir=data_dir,
        now=DEMO_CAMPAIGN_DONE,
    )
    return 1


def _object_ids_named(session: Session, data_dir: Path, snapshot: Any, name: str) -> frozenset[str]:
    """Object IDs of fictional users with this display name, from the raw snapshot."""
    from adjudicator.artifacts import read_blob
    from adjudicator.models import Artifact

    artifact = session.get(Artifact, snapshot.artifact_sha256)
    if artifact is None:
        return frozenset()
    raw = json.loads(read_blob(data_dir, artifact))
    users = raw.get("sections", {}).get("users", [])
    return frozenset(str(u["id"]) for u in users if u.get("displayName") == name and u.get("id"))


def _resources(session: Session, snapshot_id: Any) -> list[Any]:
    from adjudicator.models import Resource

    return list(session.scalars(select(Resource).where(Resource.snapshot_id == snapshot_id)))


REQUEST_LIST_TITLE = "Quarterly IT controls review (fictional)"


def seed_requests(
    session: Session, data_dir: Path, fixture_dir: Path = REQUESTS_FIXTURE_DIR
) -> int:
    """An auditor's request list with some suggestions confirmed, so the Requests screen
    shows Provided, Partial and Missing. Idempotent."""
    from adjudicator.models import RequestList
    from adjudicator.request_lists import add_link, decide_link, import_list

    path = fixture_dir / "sample-request-list.csv"
    if not path.is_file():
        return 0
    # The same tenant the other seeds use, found by GUID (an upload before seeding may
    # have created it, so it isn't necessarily flagged as the demo tenant).
    tenant = ensure_demo_tenant(session, load_story(FIXTURE_DIR), data_dir)
    if session.scalar(
        select(RequestList).where(
            RequestList.tenant_id == tenant.id, RequestList.title == REQUEST_LIST_TITLE
        )
    ):
        return 0
    request_list = import_list(
        session,
        tenant=tenant,
        title=REQUEST_LIST_TITLE,
        data=path.read_bytes(),
        filename=path.name,
        actor=ACTOR,
        data_dir=data_dir,
        auditor="Marlowe & Pike Assurance (fictional)",
        framework_key="nist-csf-2",
    )
    requests = {r.ref: r for r in request_list.requests}
    for ref in ("REQ-01", "REQ-02", "REQ-04"):
        for link in list(requests[ref].links):
            decide_link(
                session, link.id, tenant=tenant, decision="approve", actor=ACTOR, data_dir=data_dir
            )
    # REQ-02 also needs a control nothing is collected for yet: partial.
    add_link(
        session,
        requests["REQ-02"].id,
        tenant=tenant,
        actor=ACTOR,
        data_dir=data_dir,
        framework_key="nist-csf-2",
        control_ref="GV.OC-01",
    )
    return 1


def seed_demo(*, apply: bool) -> int:
    story = load_story()
    files = story["files"]
    tools = {tool: sum(1 for f in files if f["tool"] == tool) for tool in ("maester", "scubagear")}
    plan = (
        f"{story['tenant']['display_name']}: {tools['maester']} Maester and "
        f"{tools['scubagear']} ScubaGear runs, "
        f"{story['period']['start']} to {story['period']['end']}, plus 3 identity "
        "snapshots, Microsoft TCM drift collections and a completed access review; "
        "plus two more fictional tenants for the portfolio (Larchmont Legal LLP and "
        "Ostrander Precision Manufacturing)."
    )
    if not apply:
        print(f"Demo seed (dry run). Would import {plan}")
        print("Nothing was written. Run `adj demo seed --apply` to seed.")
        return 0
    from adjudicator.catalogs import load_bundle
    from adjudicator.frameworks import sync_catalogs

    settings = get_settings()
    with get_session_factory()() as session:
        synced = sync_catalogs(
            session, load_bundle(settings.catalog_dir), data_dir=settings.data_dir
        )
        report = seed(session, settings.data_dir)
        suggested = seed_suggestions(session)
        ruled = seed_rulings(session, settings.data_dir)
        excepted = seed_exceptions(session, settings.data_dir)
        snapshots = seed_identity(session, settings.data_dir)
        tcm_runs = seed_tcm(session, settings.data_dir)
        seed_ca(session, settings.data_dir)
        seed_posture(session, settings.data_dir)
        seed_policy(session, settings.data_dir)
        seed_documents(session, settings.data_dir)
        others = seed_portfolio(session, settings.data_dir)
        from adjudicator import checkpoints

        reviews = seed_access_review(session, settings.data_dir)
        request_lists = seed_requests(session, settings.data_dir)
        # Last: a checkpoint over everything, timestamped by the fictional TSA.
        head = checkpoints.create(session, data_dir=settings.data_dir, actor=ACTOR)
        stamp = seed_timestamp(session, settings.data_dir)
    print(synced.message())
    print(
        f"Demo seed applied for {report.tenant}: {report.imported} runs imported, "
        f"{report.already_present} already present; {suggested} example mapping "
        f"suggestions added for review; {ruled} ruling{'' if ruled == 1 else 's'} and "
        f"{excepted} exception{'' if excepted == 1 else 's'} recorded; "
        f"{snapshots} identity snapshot{'' if snapshots == 1 else 's'} stored; "
        f"{tcm_runs} TCM collection{'' if tcm_runs == 1 else 's'} imported; "
        f"{reviews} completed access review{'' if reviews == 1 else 's'} added; "
        f"{request_lists} evidence request list{'' if request_lists == 1 else 's'} added."
    )
    for other in others:
        print(
            f"Demo seed applied for {other.tenant}: {other.imported} runs imported, "
            f"{other.already_present} already present."
        )
    print(
        f"Ledger checkpoint {head.seq} covers entries 1 to {head.tree_size}; timestamped by "
        f"{stamp.tsa}, in-process."
    )
    return 0
