"""Demo seeding for the fictional Harbourline Dental Group tenant.

Dry run by default: ``adj demo seed`` says what it would do and
``adj demo seed --apply`` does it. Seeding is idempotent, because each import is
keyed by the file's SHA-256. The fixture story is in ``fixtures/harbourline``
(see ``fixtures/README.md``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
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


def seed_demo(*, apply: bool) -> int:
    story = load_story()
    files = story["files"]
    tools = {tool: sum(1 for f in files if f["tool"] == tool) for tool in ("maester", "scubagear")}
    plan = (
        f"{story['tenant']['display_name']}: {tools['maester']} Maester and "
        f"{tools['scubagear']} ScubaGear runs, "
        f"{story['period']['start']} to {story['period']['end']}, plus 3 identity snapshots."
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
    print(synced.message())
    print(
        f"Demo seed applied for {report.tenant}: {report.imported} runs imported, "
        f"{report.already_present} already present; {suggested} example mapping "
        f"suggestions added for review; {ruled} ruling{'' if ruled == 1 else 's'} and "
        f"{excepted} exception{'' if excepted == 1 else 's'} recorded; "
        f"{snapshots} identity snapshot{'' if snapshots == 1 else 's'} stored."
    )
    return 0
