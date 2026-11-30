"""Demo seeding for the fictional Harbourline Dental Group tenant.

Dry run by default: ``adj demo seed`` says what it would do and
``adj demo seed --apply`` does it. Seeding is idempotent, because each import is
keyed by the file's SHA-256. The fixture story is in ``fixtures/harbourline``
(see ``fixtures/README.md``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.config import ROOT_DIR, get_settings
from adjudicator.database import get_session_factory
from adjudicator.importer import import_run, record_tenant_created
from adjudicator.models import Tenant

FIXTURE_DIR = ROOT_DIR / "fixtures" / "harbourline"
ACTOR = "demo seed"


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


def seed_demo(*, apply: bool) -> int:
    story = load_story()
    files = story["files"]
    tools = {tool: sum(1 for f in files if f["tool"] == tool) for tool in ("maester", "scubagear")}
    plan = (
        f"{story['tenant']['display_name']}: {tools['maester']} Maester and "
        f"{tools['scubagear']} ScubaGear runs, "
        f"{story['period']['start']} to {story['period']['end']}."
    )
    if not apply:
        print(f"Demo seed (dry run). Would import {plan}")
        print("Nothing was written. Run `adj demo seed --apply` to seed.")
        return 0
    with get_session_factory()() as session:
        report = seed(session, get_settings().data_dir)
    print(
        f"Demo seed applied for {report.tenant}: {report.imported} runs imported, "
        f"{report.already_present} already present."
    )
    return 0
