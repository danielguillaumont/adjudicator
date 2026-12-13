# Benchmarks

Laptop-sized by default. The script generates fictional output in memory, imports it through the real importer into a fresh database in a temporary folder, and never touches your data directory.

```powershell
# PowerShell (from the repo root, with the API's virtual environment active)
python scripts/bench/import_year.py
$env:ADJ_BENCH_DAYS = "30"; python scripts/bench/import_year.py      # a quicker run
```

```bash
# bash
python scripts/bench/import_year.py
ADJ_BENCH_DAYS=30 python scripts/bench/import_year.py
ADJ_BENCH_DATABASE_URL=postgresql+psycopg://postgres:x@127.0.0.1:55440/adj_bench python scripts/bench/import_year.py
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `ADJ_BENCH_DAYS` | 365 | Days of daily runs per tenant and scanner |
| `ADJ_BENCH_TENANTS` | 3 | Tenants (1 to 3, all fictional) |
| `ADJ_BENCH_DATABASE_URL` | SQLite in the temp folder | Use an empty PostgreSQL database instead (its tables are dropped first) |
| `ADJ_BENCH_OUT` | `bench-results.json` | Where the JSON result goes |

## v4 bar: a 2,000-identity tenant

`scripts/bench/identity_2k.py` replays the fictional Pemberton Logistics tenant (1,852 members, 150 guests, 291 groups, 151 service principals, PIM) through the real collector into a fresh database, then runs v4's analysis, a full risk-ranked access review of every grant, and a writ. The browser timing uses `apps/web/e2e/bench-review.spec.ts` with the saved review response.

```powershell
python scripts/bench/identity_2k.py
$env:ADJ_BENCH_DUMP_REVIEW = "review.json"; python scripts/bench/identity_2k.py
cd apps/web; $env:ADJ_BENCH_REVIEW_JSON = "..\..\review.json"; npx playwright test --project=e2e e2e/bench-review.spec.ts
```

```bash
python scripts/bench/identity_2k.py
ADJ_BENCH_DUMP_REVIEW=review.json python scripts/bench/identity_2k.py
cd apps/web && ADJ_BENCH_REVIEW_JSON=../../review.json npx playwright test --project=e2e e2e/bench-review.spec.ts
```

Measured 2026-12-13 on a 2-CPU Linux x86_64 cloud runner, Python 3.12.13:

| Measure | SQLite | PostgreSQL 16 | Target |
| --- | --- | --- | --- |
| Collect and store the snapshot (recorded responses replayed) | 780 ms | 1.4 s | **≤ 10 s** |
| Workload identities (151 service principals) | 12 ms | 13 ms |  |
| Paths to tier 0 (16 holders found) | 305 ms | 338 ms |  |
| Separation of duties (4 rules, 2 matches) | 374 ms | 350 ms |  |
| Full access review, every grant ranked (6,611 items) | 1.8 s | 3.4 s | **≤ 15 s** |
| Review screen's API response (6,611 items, 4.6 MB) | 881 ms | 984 ms | **≤ 3 s** |
| Paths to tier 0 API | 412 ms | 293 ms |  |
| 30-day writ with workloads, tier 0 and separation of duties | 795 ms | 1.0 s |  |
| Review screen ready in Chrome (6,611 items; the first 250 rendered, risk-ranked) | 0.99 s | | **≤ 3 s** |

Before paging, rendering all 6,611 rows took 7.8 s; the screen now renders 250 at a time ("Show 250 more"), and the selected item is always shown.

## v3 bar: the same year, with checkpoints, proofs and timestamps

The year above, then a checkpoint over every entry, an inclusion proof for the middle entry, a timestamp from the in-process demo TSA (no network), the ledger verified again (now also recomputing the checkpoint's Merkle root), and a 90-day NIST CSF 2.0 writ for one tenant with every entry proven.

Measured 2026-12-13 on a 2-CPU Linux x86_64 cloud runner, Python 3.12.13:

| Measure | SQLite | PostgreSQL 16 | Target |
| --- | --- | --- | --- |
| Import 3,285 runs | 59.7 s (55 runs/s) | 61.7 s (53 runs/s) | **≤ 180 s** |
| Checkpoint over 3,289 entries | 12 ms | 15 ms | |
| Inclusion proof for one entry (12 sibling hashes) | 8.8 ms | 9.6 ms | |
| Timestamp the checkpoint (demo TSA, in-process) | 6 ms | 8 ms | |
| `adj ledger verify` with the checkpoint root (3,291 entries) | 0.77 s | 0.75 s | **≤ 5 s** |
| 90-day writ, one tenant: 1,097 entries proven, 2,192 other tenants' left out, 0.9 MB | 2.8 s | 3.0 s | |
| Portfolio (3 tenants, 5 frameworks) | 0.77 s | 0.54 s | **≤ 2 s** |

Checkpoints don't slow imports: they are made on request and at writ export, not per import (ADR 0023).

## v2 bar: a year of daily runs, 3 tenants, 3 scanners

3,285 imports (Maester, ScubaGear and Prowler, every day for 365 days, for Harbourline, Larchmont and Ostrander), then a full ledger verification (every entry's hash and signature, and every stored artifact's SHA-256), the portfolio and one tenant's NIST CSF 2.0 dockets.

Measured 2026-12-13 on a 2-CPU Linux x86_64 cloud runner, Python 3.12.13:

| Measure | SQLite | PostgreSQL 16 | Target |
| --- | --- | --- | --- |
| Import 3,285 runs | 54.7 s (60 runs/s) | 65.8 s (50 runs/s) | **≤ 180 s** |
| of which ScubaGear / Maester / Prowler | 32.4 / 12.3 / 8.6 s | 38.8 / 14.6 / 10.9 s | |
| `adj ledger verify` (3,289 entries, 3,285 artifacts) | 0.8 s | 1.45 s | **≤ 5 s** |
| Portfolio (3 tenants, 5 frameworks) | 0.78 s | 0.55 s | **≤ 2 s** |
| NIST CSF 2.0 dockets (106 controls, one tenant) | 0.12 s | 0.04 s | ≤ 1 s |

The demo data (three tenants, 271 ledger entries) verifies in 0.8 s, inside the v2 bar of 5 s.

Targets leave about three times the measured time, for slower laptops (Daniel's is a 16 GB Windows 11 machine) and background load. ScubaGear dominates import time because each report holds every product's controls. A run that misses a target is a regression to investigate before release, not a test failure: timing tests in CI would be flaky.
