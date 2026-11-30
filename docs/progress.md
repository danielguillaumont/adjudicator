# Progress

## Waiting on Daniel

Items below are blocked on something only Daniel can do. Everything else continues.

1. **Licence for the repository.** There is no `LICENSE` file (there wasn't one in The Continental either). Pick one (e.g. MIT or Apache-2.0) and add it; `pyproject.toml` deliberately has no `license` field until then.

## Where we are

- **Current phase:** Phase 1 (domain model and fixtures), branch `phase-1-domain-model`.
- **Next step:** Phase 2 (importers).
- **Local test database:** `adjudicator-test-pg` container (created in this rebuild, safe to remove) on `127.0.0.1:55440`; run PostgreSQL tests with `ADJ_TEST_POSTGRES_URL=postgresql+psycopg://postgres:test-only@127.0.0.1:55440/adj_test`.

A fresh session can resume from this file alone: read `CLAUDE.md`, `BUILD_PLAN.md`, then the latest entry below.

## Pre-flight (2026-11-30)

| Check | Result |
| --- | --- |
| git identity | `danielguillaumont` / GitHub noreply address |
| `gh auth` | logged in as `danielguillaumont`, scopes `repo`, `workflow` |
| origin | `https://github.com/danielguillaumont/adjudicator.git` (repo already renamed) |
| Docker | 29.8.1, running |
| Python | 3.12.2 |
| Node / npm | 26.13.1 / 11.20.0 (CI uses Node 24) |
| Branch protection on `main` | none; squash merge allowed. PRs are squash-merged after CI is green. |
| Docker volumes containing "continental" | `the-continental_continental_postgres_data` (Daniel's old data; never removed, reset or reused) |
| Ports already used locally | 5432 (old `continental-postgres` container), 8000, 8080, 8088 (other projects). Adjudicator uses 3000 (web) and 8400 (API); PostgreSQL is not published. |

### Baseline test results at `17171fc` (v0.3.0, before the rebuild)

| Suite | Result |
| --- | --- |
| API `pytest tests -q` (SQLite in-memory) | 126 passed, 1 warning, 36 s |
| Web `npm run test:*` (8 suites) | 111 passed, 0 failed |
| `scripts/v03/tests` | 18 passed |
| `npm run lint` / `npm run build` / `npm audit --omit=dev` | clean / OK / 0 vulnerabilities |

## Phase log

### Phase 0: Reset and rebrand (2026-11-30)

**Delivered**
- Tag `continental-final` on `17171fc` (pushed). `v0.1.0`–`v0.3.0` untouched.
- Continental docs, screenshots and v0.3 scripts moved to `docs/archive/continental/`; design system and principles rewritten for Adjudicator.
- Career modules, pages, migrations and their tests deleted. Package `app` → `adjudicator`; `pyproject.toml` with `adjudicator`/`adj` entry points; `branding.py` + `branding.ts`.
- Pure reusable modules with tests: `provenance.py`, `reviews.py`, `grounded_extraction.py` (fake provider included).
- Web: shell retargeted, same-origin `/api` proxy (runtime `ADJ_API_URL`, path allow-list, header allow-list), empty-state Overview with API health check, shared UI primitives.
- `docker compose up` (project `adjudicator`, volumes `adjudicator_pg` + `adjudicator_data`, ports on 127.0.0.1 only, PostgreSQL unpublished); `ADJ_DEMO=1` hook calls `adj demo seed --apply` (no data until Phase 2).
- `scripts/check.ps1`, `scripts/check.sh`, `scripts/ci/check_names.py`; CI: names, API (ruff, mypy, pytest, bandit, pip-audit), web (eslint, tests, build, audit), Compose smoke test, CodeQL.
- ADRs 0001 (name), 0002 (reuse vs rewrite), 0003 (new DB baseline); `docs/statuses.md`, `docs/development.md`.

**Verified locally:** `docker compose up -d` → all three services healthy, `http://127.0.0.1:3000` serves the empty Overview, `/api/health` reports the database OK through the proxy, ports `127.0.0.1:3000` and `127.0.0.1:8400` only.

**Known gaps:** the demo seed is a no-op until Phase 2; screenshot tooling is re-implemented in Phase 6.

**Merged:** PR #34 (squash), CI green (names, API, web, compose smoke, CodeQL). One CI fix on the way: Node 24's `--test` needs a glob, not a directory.

### Phase 1: Domain model and fixtures (2026-11-30)

**Delivered**
- `adjudicator/models.py`: §4 entities (Tenant, Artifact, CollectionRun, Check, CheckResult, EvidenceItem, Framework, Control, Mapping, Ruling, ControlException, LedgerEntry). Enumerations are strings with named CHECK constraints (portable; `sa.Enum(create_constraint=True)` duplicated its constraint under Alembic on PostgreSQL). `UTCDateTime` keeps datetimes aware UTC on SQLite and refuses naive values. Check results keep the tool's original outcome next to an owner override.
- New Alembic baseline `0001`; `migrations/env.py` no longer closes a caller's connection.
- `adjudicator/schemas.py`: camelCase Pydantic read models; no salts, storage paths or raw details.
- `scripts/fixtures/generate.py` (stdlib only, seeded): 85 daily Maester runs and 12 weekly ScubaGear runs for Harbourline with the scripted story; `story.json` lists schedule, events, the exception to seed and file hashes. Committed under `fixtures/harbourline/` (`-text` in `.gitattributes`).
- Contract fixtures: trimmed CISA ScubaGear 2.0.0 sample (CC0, identifiers replaced, via `scripts/fixtures/vendor_scubagear_sample.py`) and hand-written Maester 2.1 and 1.x shapes.
- CI: PostgreSQL service for the API job (the PostgreSQL migration test must run, not skip); ruff now covers `scripts/`.

**Known gaps:** none against the Phase 1 criteria.
