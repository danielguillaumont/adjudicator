"""Benchmark: a year of daily runs for 3 tenants from 3 scanners (v2 bar).

Generates fictional Maester, ScubaGear and Prowler output in memory (no files), imports
it through the real importer into a fresh database, then times the screens that read it.
Laptop-sized by default; set ADJ_BENCH_DAYS (default 365) and ADJ_BENCH_TENANTS (1-3,
default 3) to change the size, and ADJ_BENCH_DATABASE_URL to use PostgreSQL. Nothing
touches your data directory: everything goes into a temporary folder.

    PowerShell:  $env:ADJ_BENCH_DAYS = "30"; python scripts/bench/import_year.py
    bash:        ADJ_BENCH_DAYS=30 python scripts/bench/import_year.py

Results are printed and written as JSON to bench-results.json (or ADJ_BENCH_OUT).
"""

from __future__ import annotations

import json
import os
import platform
import random
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "fixtures"))
sys.path.insert(0, str(ROOT / "apps" / "api"))

HARBOURLINE_GUID = "d5ffead2-0555-4abc-b5f0-734ccd124d13"


def _env_int(name: str, default: int, low: int, high: int) -> int:
    value = int(os.environ.get(name, default))
    if not low <= value <= high:
        raise SystemExit(f"{name} must be between {low} and {high}.")
    return value


def main() -> int:
    days = _env_int("ADJ_BENCH_DAYS", 365, 1, 3650)
    tenant_count = _env_int("ADJ_BENCH_TENANTS", 3, 1, 3)
    work = Path(tempfile.mkdtemp(prefix="adj-bench-"))
    os.environ["ADJ_DATA_DIR"] = str(work / "data")
    os.environ["ADJ_DATABASE_URL"] = os.environ.get(
        "ADJ_BENCH_DATABASE_URL", f"sqlite+pysqlite:///{(work / 'bench.db').as_posix()}"
    )

    import generate as base
    import generate_portfolio as portfolio_fixtures
    from adjudicator import database
    from adjudicator.catalogs import load_bundle
    from adjudicator.config import get_settings
    from adjudicator.dockets import framework_dockets
    from adjudicator.frameworks import sync_catalogs
    from adjudicator.importer import import_run
    from adjudicator.ledger import verify_database
    from adjudicator.models import Framework, Tenant
    from adjudicator.portfolio import build_portfolio
    from sqlalchemy import select

    tenants = [
        (base.TENANT_NAME, base.DOMAIN, HARBOURLINE_GUID),
        *(
            (info["display_name"], info["primary_domain"], info["tenant_guid"])
            for info in (portfolio_fixtures.LARCHMONT, portfolio_fixtures.OSTRANDER)
        ),
    ]

    settings = get_settings()
    engine = database.get_engine()
    if engine.dialect.name == "postgresql":
        from sqlalchemy import text

        database.Base.metadata.drop_all(engine)
        with engine.begin() as connection:  # the append-only trigger's function outlives its table
            connection.execute(text("DROP FUNCTION IF EXISTS ledger_entries_append_only() CASCADE"))
    database.Base.metadata.create_all(engine)
    template = base.load_scuba_template()
    session = database.get_session_factory()()
    sync_catalogs(session, load_bundle(settings.catalog_dir), data_dir=settings.data_dir)

    ostrander = portfolio_fixtures.OSTRANDER

    def prowler_bytes(name: str, domain: str, guid: str, day: int) -> bytes:
        records = [
            portfolio_fixtures.prowler_finding(check, day, i)
            for i, check in enumerate(portfolio_fixtures.PROWLER_CHECKS)
        ]
        text = json.dumps(records)
        for old, new in (
            (ostrander["tenant_guid"], guid),
            (ostrander["primary_domain"], domain),
            (ostrander["display_name"], name),
        ):
            text = text.replace(old, new)
        return text.encode()

    imported = 0
    per_tool: dict[str, float] = {"maester": 0.0, "scubagear": 0.0, "prowler": 0.0}
    started = time.perf_counter()
    for index, (name, domain, guid) in enumerate(tenants[:tenant_count]):
        rng = random.Random(20261213 + index)  # noqa: S311 (deterministic fixtures)
        made = base.make_identity(rng, domain)
        ident = base.Identity(
            guid,
            made.breakglass,
            made.breakglass_group,
            made.mfa_policy,
            made.legacy_policy,
            made.contractor,
            made.operator,
        )
        tenant_id = None
        for day in range(1, days + 1):
            _, maester_report = base.maester_report(rng, ident, day, tenant_name=name)
            _, _, scuba = base.scuba_report(rng, ident, day, template)
            scuba["MetaData"].update(DisplayName=name, DomainName=domain)
            for tool, data in (
                ("maester", json.dumps(maester_report).encode()),
                ("scubagear", json.dumps(scuba).encode()),
                ("prowler", prowler_bytes(name, domain, guid, day)),
            ):
                t0 = time.perf_counter()
                outcome = import_run(
                    session,
                    tool=tool,
                    data=data,
                    data_dir=settings.data_dir,
                    tenant_id=tenant_id,
                    demo=True,
                    actor="benchmark",
                )
                per_tool[tool] += time.perf_counter() - t0
                tenant_id = outcome.run.tenant_id
                imported += 1
    import_seconds = time.perf_counter() - started

    t0 = time.perf_counter()
    report = verify_database(session, settings.data_dir)
    verify_seconds = time.perf_counter() - t0
    assert report.ok, report.message

    # v3: a checkpoint over every entry, one inclusion proof, a timestamp from the
    # in-process demo TSA (no network), then verification again (with the Merkle root).
    from adjudicator import checkpoints, demo_tsa, timestamping

    t0 = time.perf_counter()
    head = checkpoints.create(session, data_dir=settings.data_dir, actor="benchmark")
    checkpoint_seconds = time.perf_counter() - t0
    middle = max(1, head.tree_size // 2)
    t0 = time.perf_counter()
    proof = checkpoints.inclusion(session, middle, head.seq)
    proof_seconds = time.perf_counter() - t0
    assert checkpoints.verify_inclusion_document(proof)
    tsa = demo_tsa.load_or_create(settings.data_dir / "demo-tsa")
    t0 = time.perf_counter()
    timestamping.timestamp(
        session,
        data_dir=settings.data_dir,
        actor="benchmark",
        respond=tsa.respond,
        roots=[tsa.root],
        tsa_url="demo:",
        checkpoint_seq=head.seq,
    )
    timestamp_seconds = time.perf_counter() - t0
    t0 = time.perf_counter()
    report = verify_database(session, settings.data_dir)
    verify_with_checkpoint_seconds = time.perf_counter() - t0
    assert report.ok, report.message

    at = datetime.combine(base.START, datetime.min.time(), tzinfo=UTC) + timedelta(days=days)
    t0 = time.perf_counter()
    rows = build_portfolio(session, at)
    portfolio_seconds = time.perf_counter() - t0

    tenant = session.scalars(select(Tenant).order_by(Tenant.display_name)).first()
    framework = session.scalar(select(Framework).where(Framework.key == "nist-csf-2"))
    assert tenant is not None and framework is not None
    t0 = time.perf_counter()
    framework_dockets(session, tenant, framework, at)
    dockets_seconds = time.perf_counter() - t0

    # A writ for the last 90 days of one tenant: every entry proven in the checkpoint.
    from adjudicator.writ import export_writ, parse_period

    end = (at - timedelta(days=1)).date()
    period = parse_period((end - timedelta(days=89)).isoformat(), end.isoformat(), today=at.date())
    t0 = time.perf_counter()
    writ = export_writ(
        session,
        data_dir=settings.data_dir,
        tenant=tenant,
        framework=framework,
        period=period,
        include_raw=False,
        actor="benchmark",
        now=at,
    )
    writ_seconds = time.perf_counter() - t0
    session.close()

    result: dict[str, Any] = {
        "measuredAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": (
            f"{platform.system()} {platform.machine()}, {os.cpu_count()} CPUs, "
            f"Python {platform.python_version()}"
        ),
        "database": engine.dialect.name,
        "days": days,
        "tenants": tenant_count,
        "runsImported": imported,
        "importSeconds": round(import_seconds, 1),
        "importSecondsByTool": {k: round(v, 1) for k, v in per_tool.items()},
        "runsPerSecond": round(imported / import_seconds, 1),
        "ledgerEntries": report.checked,
        "ledgerVerifySeconds": round(verify_seconds, 2),
        "portfolioSeconds": round(portfolio_seconds, 2),
        "portfolioTenants": len(rows),
        "docketsNistSeconds": round(dockets_seconds, 2),
        "checkpointTreeSize": head.tree_size,
        "checkpointSeconds": round(checkpoint_seconds, 3),
        "inclusionProofSeconds": round(proof_seconds, 4),
        "inclusionProofSiblings": len(proof["path"]),
        "timestampSeconds": round(timestamp_seconds, 3),
        "ledgerVerifyWithCheckpointSeconds": round(verify_with_checkpoint_seconds, 2),
        "writ90DaysSeconds": round(writ_seconds, 2),
        "writ90DaysEntries": writ.manifest["ledger"]["entries"],
        "writ90DaysOmittedEntries": writ.manifest["ledger"]["omittedEntries"],
        "writ90DaysBytes": len(writ.data),
    }
    print(json.dumps(result, indent=2))
    out = Path(os.environ.get("ADJ_BENCH_OUT", "bench-results.json"))
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
