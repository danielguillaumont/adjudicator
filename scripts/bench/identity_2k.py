"""Benchmark: the 2,000-identity Pemberton tenant through v4's analysis (v4 bar).

Replays the recorded (fictional) Graph responses in fixtures/pemberton-identity through
the real collector into a fresh database, then times what v4 adds: workload identities,
paths to tier 0, separation of duties, a full risk-ranked access review (every grant),
the review screen's API response, and a writ. Nothing touches your data directory:
everything goes into a temporary folder. Set ADJ_BENCH_DATABASE_URL to use an empty
PostgreSQL database (its tables are dropped first).

    PowerShell:  python scripts/bench/identity_2k.py
    bash:        python scripts/bench/identity_2k.py

Results are printed and written as JSON to bench-identity.json (or ADJ_BENCH_OUT).
ADJ_BENCH_DUMP_REVIEW=path also saves the review screen's API response, for timing the
screen in a browser (apps/web/e2e/bench-review.spec.ts).
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))
FIXTURE = ROOT / "fixtures" / "pemberton-identity"
TAKEN = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)


def timed[T](results: dict[str, float], name: str, fn: Callable[[], T]) -> T:
    start = time.perf_counter()
    value = fn()
    results[name] = round(time.perf_counter() - start, 3)
    print(f"  {name:38} {results[name]:7.3f} s", flush=True)
    return value


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="adj-bench-id-"))
    os.environ["ADJ_DATA_DIR"] = str(work / "data")
    os.environ["ADJ_DATABASE_URL"] = os.environ.get(
        "ADJ_BENCH_DATABASE_URL", f"sqlite+pysqlite:///{(work / 'bench.db').as_posix()}"
    )
    (work / "data" / "sod").mkdir(parents=True)
    # The tenant's own rules sit in its data folder, as they would for a real tenant.
    shutil.copy(ROOT / "fixtures/pemberton-sod/sod-rules.toml", work / "data" / "sod")

    from adjudicator import database
    from adjudicator.access_review import ITEM_GROUPS
    from adjudicator.campaigns import create_campaign, parse_scope
    from adjudicator.catalogs import load_bundle
    from adjudicator.config import get_settings
    from adjudicator.dockets import get_framework
    from adjudicator.frameworks import sync_catalogs
    from adjudicator.graph_client import GraphClient
    from adjudicator.graph_replay import load_recording, replay_transport
    from adjudicator.identity_collect import collect, fixed_clock
    from adjudicator.identity_store import store_snapshot
    from adjudicator.main import create_app
    from adjudicator.models import Tenant
    from adjudicator.sod_store import rules_for, snapshot_matches
    from adjudicator.tier0_store import snapshot_paths
    from adjudicator.workload_store import assess_snapshot
    from adjudicator.writ import export_writ, parse_period
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    get_settings.cache_clear()
    engine = database.get_engine()
    if engine.dialect.name == "postgresql":
        database.Base.metadata.drop_all(engine)
    database.Base.metadata.create_all(engine)
    settings = get_settings()
    data_dir = settings.data_dir
    story = json.loads((FIXTURE / "story.json").read_text(encoding="utf-8"))
    results: dict[str, float] = {}
    counts: dict[str, Any] = {}
    print(f"Pemberton Logistics (fictional): {json.dumps(story['counts'])}")

    with Session(engine) as session:
        sync_catalogs(session, load_bundle(settings.catalog_dir), data_dir=data_dir)
        tenant = Tenant(
            display_name=story["tenant"]["displayName"],
            primary_domain=story["tenant"]["primaryDomain"],
            tenant_guid=story["tenant"]["tenantGuid"],
        )
        session.add(tenant)
        session.commit()
        recording = load_recording(FIXTURE / "snapshot.json")

        def snapshot() -> Any:
            with GraphClient(
                lambda: "bench", transport=replay_transport(recording), sleep=lambda _s: None
            ) as client:
                raw = collect(client, tenant_guid=str(tenant.tenant_guid), clock=fixed_clock(TAKEN))
            return store_snapshot(session, tenant=tenant, raw=raw, data_dir=data_dir, actor="bench")

        outcome = timed(results, "collect + store snapshot (replayed)", snapshot)
        snap = outcome.snapshot
        salt = tenant.redaction_salt
        workloads = timed(
            results, "workload identities", lambda: assess_snapshot(session, snap, salt)
        )
        paths = timed(results, "paths to tier 0", lambda: snapshot_paths(session, snap, salt))
        matches = timed(
            results,
            "separation of duties",
            lambda: snapshot_matches(session, snap, salt, rules_for(settings)),
        )
        campaign = timed(
            results,
            "full risk-ranked review (create)",
            lambda: create_campaign(
                session,
                tenant=tenant,
                name="Full review",
                scope=parse_scope(list(ITEM_GROUPS), None),
                reviewers=None,
                due_at=TAKEN + timedelta(days=30),
                actor="bench",
                data_dir=data_dir,
                now=TAKEN,
                snapshot=snap,
            ),
        )
        counts.update(
            workloads=len(workloads),
            tier0Holders=len(paths),
            sodMatches=len(matches),
            reviewItems=len(campaign.items),
            flagged=sum(1 for i in campaign.items if i.facts["risk"]["level"] != "routine"),
        )
        campaign_id = str(campaign.id)
        snapshot_id = str(snap.id)
        tenant_id = tenant.id

    with TestClient(
        create_app(), base_url="http://127.0.0.1", headers={"X-Adjudicator-Client": "bench"}
    ) as client:
        detail = timed(
            results,
            "review screen API (all items)",
            lambda: client.get(f"/api/access/campaigns/{campaign_id}"),
        )
        assert detail.status_code == 200, detail.text
        counts["reviewScreenBytes"] = len(detail.content)
        dump = os.environ.get("ADJ_BENCH_DUMP_REVIEW")
        if dump:  # for timing the screen in a browser (docs/benchmarks.md)
            Path(dump).write_bytes(detail.content)
        timed(
            results,
            "tier-0 API",
            lambda: client.get(f"/api/identity/snapshots/{snapshot_id}/tier0"),
        )

    with Session(engine) as session:
        tenant = session.get(Tenant, tenant_id)
        assert tenant is not None
        exported = timed(
            results,
            "writ with identity analysis",
            lambda: export_writ(
                session,
                data_dir=data_dir,
                tenant=tenant,
                framework=get_framework(session, "nist-csf-2"),
                period=parse_period("2026-11-01", "2026-11-30", today=TAKEN.date()),
                include_raw=False,
                actor="bench",
                now=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            ),
        )
        counts["writBytes"] = len(exported.data)

    out = {
        "measuredAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "database": engine.dialect.name,
        "machine": f"{os.cpu_count()}-CPU {platform.system()} {platform.machine()}",
        "python": platform.python_version(),
        "fixture": story["counts"],
        "counts": counts,
        "seconds": results,
    }
    target = Path(os.environ.get("ADJ_BENCH_OUT", "bench-identity.json"))
    target.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(counts))
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
