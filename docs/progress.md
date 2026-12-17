# Progress

## Waiting on Daniel

Items below are blocked on something only Daniel can do. Everything else continues.

1. **Microsoft Graph app registration (Phase 14, when you're ready).** Everything for identity snapshots runs on recorded fictional responses. To collect from your tenant, follow `docs/graph-permissions.md`: create a certificate, register a read-only app, grant the listed permissions with admin consent, then run `adj collect identity`. Nothing has been run against any tenant. The **remediation app** for direct execution is optional and separate (same doc, "The remediation app"). The default path needs no write app: you run the generated script yourself.
2. **Microsoft TCM setup (v2 M3, optional).** To collect configuration drift, add the TCM service principal to the tenant, create monitors, and grant the reader app `ConfigurationMonitoring.Read.All` (`docs/tcm.md`). Then run `adj collect tcm`. Built and tested on fictional recorded responses only.
4. **NIST's CSF 2.0 ↔ SP 800-53 crosswalk (v3 M5, optional).** The crosswalk importer reads the OSCAL mapping model; NIST publishes this crosswalk only as a spreadsheet on csrc.nist.gov, which this build environment can't reach. Either allow `csrc.nist.gov` for these sessions (claude.ai → Settings → Capabilities), or download "CSF 2.0 Informative References" (https://www.nist.gov/cyberframework/informative-references → Download English (xlsx)) and commit it under `fixtures/oscal/nist-crosswalk/`; the next session will check its layout and add a converter.
5. **Social preview image.** Uploaded once by Daniel. A redesigned image was made on 2026-11-30; if it isn't in the repo's Settings → General → Social preview yet, upload `docs/brand/social-preview.png` (GitHub has no API for it).

6b. **Grant `Policy.Read.All` (v5 M1, when you're ready).** Conditional Access collection (`adj collect ca`) needs this read-only permission on the reader app (docs/graph-permissions.md). Everything is built and tested on fictional recorded responses; nothing has been run against any tenant.
6c. **Grant `Policy.Read.AuthenticationMethod` and `SecurityEvents.Read.All` (v5 M2, when you're ready).** For `adj collect auth-methods` and `adj collect secure-score` (docs/posture.md). Both read-only. Built and tested on fictional recorded responses only.

## Where we are

- **Mode:** roadmap mode (since 2026-12-12). The phase plan is complete through Phase 12B; Phases 13–16 are folded into v7/v9/v10. Source of truth: `docs/roadmap/ROADMAP.md` and the current `docs/roadmap/vN-plan.md`.
- **Released:** v1.1.1 "Brand and live demo". **v2.0.0 "Many Witnesses" released** 2026-12-13 (tag on c825091).
- **Current version:** v3 "Notarised" (`docs/roadmap/v3-plan.md`). **v3.0.0 "Notarised"** (198c075) and **v4.0.0 "Blood Oath"** (f6c8f98) released 2026-12-13. **Current:** v5 "Rules of the Table" (`docs/roadmap/v5-plan.md`). **v5.0.0 "Rules of the Table" released** 2026-12-17. **Next:** the v6 plan (`docs/roadmap/v6-plan.md`), per `docs/roadmap/ROADMAP.md`.
- **Live site:** https://danielguillaumont.github.io/adjudicator/ (demo at `/demo/`, sample writ at `/sample-writ/`), deployed by `.github/workflows/pages.yml` on pushes to `main`.
- **Local test database:** on the laptop, the `adjudicator-test-pg` container on `127.0.0.1:55440`; in a cloud session, a local PostgreSQL on the same port. `ADJ_TEST_POSTGRES_URL=postgresql+psycopg://postgres:test-only@127.0.0.1:55440/adj_test`.

A fresh session can resume from this file alone: read `CLAUDE.md`, `docs/roadmap/ROADMAP.md`, the current `vN-plan.md`, then the latest entry below.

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

**Merged:** PR #35 (squash), CI green first time.

### Phase 2: Importers (2026-11-30)

**Delivered**
- Pure parsers in `adjudicator/parsers/` (`scubagear-1`, `maester-1`): UTF-8 with or without BOM, stdlib `html.parser` to strip ScubaGear's embedded HTML (no regex on HTML), outcome mapping per ADR 0004, owner overrides (Omitted / Incorrect result) kept next to the original result, Maester `Tag`/`Block` kept. Refusals are specific ("This is Maester output, not ScubaGear…"); 50 MB cap, JSON depth 64 (linear pre-scan), 5,000 results.
- `adjudicator/redaction.py`: UPNs/emails, GUIDs and IPv4/IPv6 become HMAC-salted tokens (`user-…`, `id-…`, `ip-…`) per tenant before storage, including override notes and attributes.
- `adjudicator/artifacts.py`: content-addressed raw files under `data/artifacts/<ab>/<sha256>`, atomic write, 0600. Never served by the API.
- `adjudicator/importer.py`: tenant detection by Microsoft tenant ID (first import creates the tenant; mismatches are refused), idempotent by SHA-256, check upsert, redacted results.
- API: `GET /api/tenants`, `GET /api/runs`, `GET /api/runs/{id}`, `POST /api/runs` (multipart). Writes need `X-Adjudicator-Client`; unknown `Host` headers are refused (ADR 0005).
- CLI: `adj import scubagear|maester PATH [--tenant ID]` (file or folder). `adj demo seed [--apply]` now imports the 97 Harbourline runs (dry run by default, idempotent). The API image includes `fixtures/harbourline`.
- Web: **Import results** screen (tool, file, tenant, result notice, recent runs); Overview empty state links to it; the proxy forwards the client header and refuses bodies over 51 MB.
- Docs: `docs/importing.md`, ADR 0004 (outcome mapping), ADR 0005 (request guards).

**Known gaps**
- The demo exception in `story.json` is not seeded yet: it needs controls (Phase 4) and the exceptions API (Phase 5).
- The artifact permission test runs only on POSIX (CI); Windows has no 0600 mode.

**Merged:** PR #36 (squash), CI green first time, including the Compose demo seed (97 runs).

### Phase 3: Evidence ledger (2026-11-30)

**Delivered**
- `adjudicator/ledger.py`: one global hash chain; `entry_hash = sha256(prev_hash || canonical_json({seq, tenantId, type, actor, createdAt, payloadSha256}))`, Ed25519 signature over the hash (ADR 0006). Appends happen in the caller's transaction (PostgreSQL advisory lock). Imports append `run.imported`; tenant creation appends `tenant.created`.
- `adjudicator/keys.py`: the key is created on first append in `data/keys/` (0600, folder 0700) and never logged. Appends are refused if entries exist but the key is gone.
- Append-only three ways: no code path, ORM guards (`LedgerImmutable` on modify, delete or bulk update/delete), and database triggers (migration `0002`: SQLite and PostgreSQL, PostgreSQL also refuses TRUNCATE).
- `adj ledger verify [--skip-artifacts]`: walks the chain, checks signatures and re-hashes artifact files, and reports the first broken entry precisely (exit 1).
- API: `GET /api/ledger` (filter by type or tenant, paged, per-entry verified flag) and `GET /api/ledger/verify`. No write routes.
- Web: **Ledger** screen (evidence history) with the verification banner, an entry-type filter, linked run/file/tenant, per-entry check and paging.
- Docs: `docs/ledger.md` and ADR 0006. CI runs `adj ledger verify` inside the Compose stack and checks the key's file mode.

**Known gaps**
- Removing the newest entries is not detectable from the database alone (documented). Writs anchor the head in Phase 7.
- Key permission tests run only on POSIX (CI and the Compose container).

### Phase 4: Frameworks and mappings (2026-11-30)

**Delivered**
- `catalogs/`: NIST CSF 2.0 (106 subcategories, public domain, extracted from CSWP 29 by `scripts/catalogs/extract_nist_csf.py`) and CISA SCuBA (109 policies, CC0, from the vendored ScubaGear sample). CIS M365 v7.0.0 (the 144 IDs Maester tests; a subagent collected them from Maester's MIT-licensed tests), ISO/IEC 27001:2022 Annex A (93) and SOC 2 TSC (61), as IDs plus self-written titles of 60 characters or fewer.
- `catalogs/mappings/`: 25 Maester and 109 ScubaGear curated NIST mappings with rationales. Automatic ScubaGear→SCuBA and Maester CIS→CIS mappings.
- `adjudicator/catalogs.py` (pure schema and licensing validation), `frameworks.py` (additive sync ledgered as `catalog.synced`, owner text, decisions ledgered as `mapping.decided`), `mapping_suggestions.py` (grounded request and all-or-nothing validation), `ai_providers.py` (Anthropic, OpenAI, offline; stdlib HTTPS).
- Migration `0003`: framework source and catalog hash, control position and owner text, mapping `suggested_by`, `decided_by` and `decision_note`.
- API: `GET /api/frameworks`, `/api/frameworks/{key}`, `/api/mappings`, `/api/checks`, `/api/ai`; `POST /api/mappings`, `/api/mappings/{id}/decision`, `/api/mappings/suggestions`.
- CLI: `adj catalog validate|sync|list|import-text`. `adj db upgrade` syncs catalogs and creates the SQLite folder on a fresh clone.
- Web: **Frameworks** screen (Setup group) with the review queue (approval cards), the suggestion panel with consent, framework cards and the control table.
- The demo seed adds 3 labelled offline example suggestions. The Compose ledger had 99 entries after Phase 4.
- CI and check scripts run `adj catalog validate`. Docs: `docs/frameworks.md`, ADR 0007.

**Known gaps**
- The Anthropic and OpenAI providers are tested only against recorded fake responses; no live call has been made, and none will be without Daniel's key.
- Catalog sync never retires controls removed from a catalog (ADR 0007).
- CIS coverage is limited to the recommendations Maester tests (not the whole benchmark).

### Phase 5: Dockets, rulings and exceptions (2026-11-30)

**Delivered**
- `adjudicator/status.py` (pure): control status, stale overlay and reasons; ruling evidence fingerprints over outcomes and file hashes, with plain-language change descriptions. Tested over every combination of 0–3 checks × 8 outcomes × files × exception (2,340 cases), plus Hypothesis properties.
- `adjudicator/dockets.py`: point-in-time latest results, dockets per framework, rulings (staleness via `reviews.py`), exceptions (≤ 365 days, active/expired/scheduled) and manual PDF/PNG evidence. Every write is ledgered (`ruling.recorded`, `exception.created`, `document.added`).
- API: `GET /api/dockets/{framework}`, `GET /api/dockets/{framework}/controls/{ref}`, `POST …/rulings`, `POST …/exceptions`, `POST …/evidence`, `GET /api/exceptions`, all with `?at=` and `tenantId`.
- Web: **Dockets** screen (Evidence group) with a status-filtered navigator, a detail pane and forms for a ruling, an exception and evidence. Status chips follow design system §20.
- Demo seed records the story's exception (2026-10-22 → 2026-11-21). The Compose ledger now has 100 entries.
- Playwright e2e (`apps/web/e2e`, `scripts/e2e/serve_api.py`) and a CI job. ADR 0008; `docs/statuses.md` details.
- Fixes found along the way: CI `run` steps now use bash with pipefail (`pytest | tee` could hide failures); phone-width horizontal scrolling on Import, Frameworks and Dockets.

**Known gaps**
- Manual evidence files are not viewable or downloadable in the UI (by design for now; exports in Phase 7 include them).
- Exceptions can't be revoked early; a short new expiry is the workaround. Revocation would be a new ledgered entry type (later phase if needed).

### Phase 6: Overview and design pass (2026-11-30)

**Delivered**
- `adjudicator/drift.py` (pure):
  - diffs between two runs (new failure, now passing, other change, new check, removed check);
  - drift events between consecutive runs of each tool (skips ignored);
  - UTC day coverage, with unknown days counted.
- `adjudicator/overview.py` and `GET /api/overview`:
  - per-framework status counts;
  - per-tool latest run, outcome counts and day coverage over 30 days;
  - drift; stale rulings; exceptions expiring in the next 30 days or expired in the last 30.
- `GET /api/runs/{id}/diff?against=`: defaults to the previous run of the same tool and tenant; refuses runs of a different tool or tenant.
- **Web:**
  - Overview rewrite.
  - New **Runs** screen (Evidence group): list with a tool filter, detail with redacted results, and diff against any run.
  - Ledger rows link to their subject.
- **Design pass:**
  - element resets moved into `@layer base`, which fixed light-on-gold primary buttons;
  - `text-muted` raised to `#948F87` (AA on every surface);
  - `TableScroll` keyboard-scrollable regions;
  - underlined inline links.
- **Screen checks:**
  - `e2e/readiness.ts` is the v0.3 readiness classifier ported to Playwright, with unit tests.
  - `e2e/screens.spec.ts` checks 6 screens × 2 widths for identity, overflow and axe (no serious or critical violations) in CI.
  - `npm run screenshots` writes `docs/screenshots/`. ADR 0009.

**Known gaps**
- The run list loads at most 500 runs (no paging yet; the demo has 97).
- Drift shows at most 12 events from the last 30 days; older drift is visible through the Runs diff.
- Collection coverage uses a fixed 30-day window; selectable periods arrive with the Phase 8 timeline.

### Phase 7: Writ, the evidence pack (2026-11-30)

**Delivered**
- `adjudicator/writ.py`: `collect` (read-only), `package` (signed manifest, zip) and `export_writ` (also ledgers `writ.exported`). `writ_summary.py` renders the self-contained report. `writ_verify.py` is the standalone verifier (stdlib + `cryptography`), shipped in every writ as `verify.py`.
- **Format `adjudicator-writ/1`** (ADR 0010):
  - the ledger chain from entry 1, with other tenants sealed;
  - indexes cross-checked against their ledger entries;
  - owner text redacted with flags;
  - raw output only with `--include-raw`.
- **API:**
  - `POST /api/writs` returns the zip;
  - `GET /api/writs` lists exports from the ledger, plus the key ID;
  - `GET /api/writs/summary` is an unsigned preview with a strict CSP.
- **CLI:** `adj export writ`, `adj verify`, `adj ledger key`.
- **Web:** **Writs** screen (Evidence group): the export form with the raw-output warning, a preview link, the key ID for auditors, and the export history. The proxy forwards CSP headers.
- `drift.cadence`: each tool's usual run interval, and gaps longer than it.
- **Demo:** the story now includes a ruling on PR.AA-03 (day 25) that goes stale on day 31. The ledger has 101 entries, and the CI compose check is updated.
- **Tests:**
  - `tests/test_writ.py`: round trip; changing every file in turn fails and names it; missing and extra files; key pinning; unsafe zip paths; sealed tenants; redaction; raw opt-in; summary with no external resources and no score; verifier imports; `verify.py` run standalone; period errors; API; CLI.
  - Playwright: Writs and writ summary in the screen checks (axe, identity, overflow), and a download test.
- `docs/writs.md`, `docs/sample-writ/` (verifies with key ID `aa2d13750372b753`).

**Known gaps**
- Status over the period is start and end plus check changes. Daily status and measured coverage arrive in Phase 8, which also adds the writ's coverage table.
- The writ always starts the ledger at entry 1. Fine for years of daily runs; a signed checkpoint could replace it later.

### Release v1.0.0 "Ledger" (2026-11-30)

**Delivered**
- **README rewritten** per BUILD_PLAN §7:
  - hero `docs/screenshots/docket-drift.png`: PR.AA-03 on 2026-10-02, Failing, with a stale ruling;
  - "Why not just Maester or ScubaGear?";
  - a 60-second start with `ADJ_DEMO=1` (PowerShell and bash);
  - what works, with a link to the sample writ;
  - the licensing note;
  - the five-line security model;
  - origins.
- **`docs/threat-model.md`:** STRIDE over what v1.0 ships, each mitigation pointing to its test. Graph, remediation, ingest, webhooks, AI and MCP get added when they land.
- **`docs/demo.gif`:** built by `scripts/demo/make_gif.py` from the identity-verified screenshots. Pillow is pinned in `scripts/demo/requirements.txt` and isn't an app dependency.
- **Dockets View as of:** the `at` URL parameter and date field. Past views are read-only. The docket header now flags a stale ruling.
- **Fix:** stale-ruling reasons date the change from when the new outcome began (`status.outcome_since`). Before, "MT.1009 changed from pass to fail on 2026-11-29" showed in the sample writ, although it had been failing since 10-22.
- **Fix:** ledger links are always underlined (axe link-in-text-block; CI caught it once a writ export appeared in the ledger).
- Versions bumped to 1.0.0. The sample writ was regenerated (key ID `aa2d13750372b753`).

**Known gaps**
- No `LICENSE` yet (Waiting on Daniel).
- `npm run test:e2e` and `npm run screenshots` serve the last `next build`. Run `npm run build` first (see `docs/development.md`).

### Phase 8: Timeline and period coverage (2026-11-30)

**Delivered**
- **Pure modules:**
  - `timeline.py`: `daily_statuses` and `coverage`; a day is observed only when a mapped tool ran;
  - `period.py`: period validation shared with writs.
- `history.py`, the query layer: `control_timelines` for one or many controls (about 0.3 s per framework on the demo).
- `drift.DriftEvent.previous_run_id`, so changes link both runs.
- **API:** `GET /api/dockets/{framework}/controls/{ref}/timeline` (default: 90 days ending today; specific 422 errors).
- **Web:** the docket's **Over the period** section has:
  - period fields;
  - the coverage line;
  - an accessible strip (each day carries its status as text);
  - a legend with counts;
  - unknown ranges;
  - check changes linked to both runs.
- **Writ:** a coverage table in `summary.html`, plus `coverage` and `dailyStatus` in `controls.json`.
- **Docs:** ADR 0011, `docs/statuses.md` (Period coverage), `docs/writs.md`.
- **Tests:**
  - `tests/test_timeline.py`: pure rules; a Hypothesis property that no day without a run is ever satisfied; exact story numbers (PR.AA-03, PR.AA-02, PR.IR-03, PR.DS-01, MS.AAD.1.1v1); unknown days equal days without a mapped-tool run, across three frameworks; drift events link both runs; API and its errors.
  - `test_writ.py::test_writ_has_a_coverage_table`.
  - Web: `tests/timeline.test.mjs`. Playwright: `e2e/timeline.spec.ts`; the screen checks now require "Over the period".

**Known gaps**
- None for the acceptance criteria.

### Phase 9: Identity snapshots from Microsoft Graph (2026-11-30)

**Delivered**
- **Pure modules:**
  - `identity.py`: normalisation into principals, resources and grants; grant fingerprints; the privileged-role and high-privilege permission lists; diff.
  - `graph_client.py`: GET-only paging client with `Retry-After` handling; refuses a nextLink to another host; keeps the token out of errors.
  - `identity_collect.py`: licence-aware collector; `missing` (permission refused, so partial) versus `unknowns` (licence); `User.Read.All` is the one hard requirement.
  - `graph_auth.py`: MSAL certificate and device-code sign-in only.
  - `graph_replay.py`: recorded-response transport for tests and the demo.
- **Storage:** `identity_store.py` and migration 0004 (`identity_snapshots`, `identity_principals`, `identity_resources`, `identity_grants`). The raw snapshot is a content-addressed artifact, stored idempotently, with an `identity.snapshot` ledger entry.
- **API:** `/api/identity/snapshots`, `/snapshots/{id}`, `/snapshots/{id}/grants`, `/diff`. Everything personal is redacted to tokens.
- **CLI:** `adj collect identity` (refuses the demo tenant), `adj import identity`, `adj identity whois` (local only).
- **Web:** Excommunicado · Access reviews → **Snapshots**:
  - privileged roles and holders;
  - apps (owners, high-privilege permissions, expiring credentials);
  - guests by domain;
  - the diff between any two snapshots;
  - partial and unknown banners;
  - ledger rows link to their snapshot.
- **Fixtures:** `fixtures/harbourline-identity/` (days 1, 45 and 88), from `scripts/fixtures/generate_identity.py`. The demo now has 104 ledger entries, and the CI compose check is updated.
- **Docs:** `docs/graph-permissions.md` (each permission checked against Microsoft Learn, with the reason and licence notes, and certificate setup in PowerShell and bash), `docs/identity.md`, ADR 0012, `docs/statuses.md` (Unknown data from Microsoft Graph), `fixtures/README.md`.
- **Tests:**
  - `test_graph_client.py` (respx): paging, throttling and giving up, foreign nextLink, no token in errors, GET only, full replay of all three recordings, a 403 on users naming User.Read.All, a 403 on grants giving a partial snapshot naming Directory.Read.All, no licence or no AuditLog permission giving unknown sign-in, P2 PIM eligibility, an object vanishing mid-collection, a 500 in one section.
  - `test_identity.py`: fixture determinism, story counts, normalisation, diff (day 45 → 88: the new Global Admin), storage idempotency and the ledger, tenant mismatch refused, API and its errors, **no raw name, UPN or object ID in any identity or ledger response**, CLI.
  - `test_graph_auth.py`: fake MSAL with a throwaway certificate; no secret code path.
  - Web: `tests/identity.test.mjs`; Playwright `e2e/identity-snapshots.spec.ts`; screen checks for `access-snapshots`.

**Known gaps**
- Group member lists in Graph v1.0 omit service principals (a documented Microsoft issue), so an app's group memberships may be incomplete.
- PIM eligibility is tested only with a mocked P2 response; the fictional tenant has P1.

### Phase 10: Review campaigns (2026-11-30)

**Delivered**
- **Pure modules:**
  - `access_review.py`: item groups; the eight recommendation rules; the state hash; coverage (unreviewed, current or stale against the newest covering review); justification rules.
  - `review_sheets.py`: hand-written XLSX and CSV writers; a defusedxml reader with size, member, ratio and row limits; per-campaign HMAC row checks; all-or-nothing validation.
- **Storage:** migration 0005 (`access_settings`, `review_campaigns`, `review_items`, and the `access_review` evidence kind). The local sheet secret is `data/keys/review-sheets.key` (0600).
- **Service and API:** `campaigns.py` and `/api/access/*` (settings, groups, coverage, campaigns, preview, decisions, sheets, import, complete). Six new ledger types.
- **Completion:** freezes the decisions, stores a redacted JSON report artifact, and adds `access_review` evidence to PR.AA-05, CC6.2, CC6.3, 5.15 and 5.18, so it shows in dockets and writs.
- **Overview:** an access-review card (present time only).
- **Web:** Excommunicado · Access reviews → **Campaigns**:
  - coverage and the list of reviews;
  - the new-review form, with a live preview;
  - the two-pane review workspace (K/R/N, filters, search, bulk select, sheets, completion);
  - the completed summary, with evidence links;
  - review settings;
  - ledger rows link to their review;
  - dockets label the report.
- **Demo:** "Autumn access review" on the day-45 snapshot, completed 20 Oct 2026. It has 62 items: 55 keep and 7 revoke. The Practice manager's 21 guest decisions go through a real CSV export and import. The demo ledger now has 176 entries, and CI expects that.
- **Docs:** `docs/access-reviews.md`, `docs/review-rules.md`, ADR 0013, `docs/statuses.md` (access reviews), `docs/threat-model.md` (sheet HMAC, hostile XLSX, decisions, redaction).
- **Tests:**
  - `test_access_review.py`: every rule against the fixture story (the disabled Global Admin; 3 inactive guests; 7 Global Admins over a limit of 4; standing admin only with P2; Legacy backup agent with no owner; Payroll export's credential on day 88 but not day 45; the oldvendor guest; break-glass), unknown sign-in never inactive, scope grouping, justification rules, **the day-70 Global Admin unreviewed after the day-45 review**, and the leaver's memberships stale.
  - `test_review_sheets.py`: XLSX and CSV round trips; an Excel-style re-save with shared strings; tampered, foreign, duplicate and unknown rows; entity expansion and XXE refused; zip bomb; wrong files.
  - `test_campaigns.py`: the demo review and its ledger; staleness through the API; evidence in dockets and the writ; create, preview and errors; decisions, bulk and justifications; completion blocked and then frozen; overdue; sheets over HTTP (round trip, tampered row with nothing applied, foreign campaign); settings; the overview card; **no raw identifier in any access response**.
  - Web: `tests/campaigns.test.mjs`. Playwright `e2e/campaign.spec.ts`: a full campaign from creation to completion, through to the docket and the ledger. Screen and axe checks for `access-campaigns`, `access-review`, `access-new` and `access-settings` at both viewports.

**Known gaps**
- Reviewers are labels, not accounts. Anyone using the app can record a decision for any reviewer. Owner login arrives in Phase 12.
- Revocations are not carried out yet; Phase 11 adds generated remediation scripts and verification.

**Merged:** PR #45 (squash). CI went green after one fix: CI uploads a Maester run before seeding the demo, which creates the tenant without the demo flag. So the access-review seed now finds the tenant by GUID, as the other seeds do, and there's a regression test.

### Phase 11: Remediation ("excommunication") (2026-11-30)

**Delivered**
- **Locators:** `identity.normalise` now also returns raw Graph identifiers per grant fingerprint (role assignment, group, app role assignment, delegated grant and scopes). They sit beside the grants, so state hashes don't change, and they are never stored in the database.
- **Pure module `remediation.py`:**
  - targets and the one Graph request each;
  - a request allow-list;
  - the guardrails: last enabled Global Administrator, directly or through a group; break-glass; operator; no locator; unsafe request;
  - least-privileged permissions per plan;
  - the plan hash;
  - verification;
  - the PowerShell script.
- **Storage:** migration 0006 (`remediations`: states and reasons, no raw IDs) and seven ledger types (`remediation.*`).
- **Service `remediation_store.py`:**
  - plan on completion;
  - re-plan on every script or dry run (break-glass changes block or unblock);
  - settle open revocations whenever a snapshot is stored;
  - the script download;
  - the API view.
- **Direct execution `remediation_execute.py`:**
  - the flag;
  - a separate client ID;
  - the operator, tenant and permissions read from the token;
  - a live Global Administrator count;
  - a dry run ledgered with the plan hash, valid for 24 hours;
  - `--confirm-domain`;
  - an allow-listed `GraphWriter` (no redirects, throttling retried);
  - a stop at the first unexpected error, with errors redacted.
- **CLI:** `adj remediate plan | script | verify | dry-run | execute`.
- **API:** `GET /api/access/campaigns/{id}/remediation` and `POST …/remediation/script` (`includeRawIds: true` required).
- **Web:** the completed review gains **Excommunication (approved revocations)**:
  - each revocation's state and reason;
  - a summary line;
  - the script download behind an acknowledgement;
  - a note when direct execution is on.

  Ledger rows for `remediation.*` are summarised and link to the review.
- **Demo:** the Autumn review also revokes the referrals guest who leaves on day 75 (8 revokes, 54 keeps). After seeding, 1 revocation is verified by the day-88 snapshot and 7 are not observed. The demo ledger has 185 entries, and CI expects that.
- **Docs:**
  - `docs/remediation.md` (new);
  - the remediation app in `docs/graph-permissions.md`, verified against Microsoft Learn on 2026-11-30;
  - ADR 0014;
  - `docs/access-reviews.md`, `docs/statuses.md`, `docs/threat-model.md` (six STRIDE rows), `.env.example`.
- **Tests:**
  - `test_remediation.py`:
    - each guardrail blocks with its message, including Global Administrator through a group and disabled admins;
    - the allow-list refuses user, group and app deletes, `members` without `$ref`, and odd bodies;
    - delegated scope reduction;
    - permissions and the plan hash;
    - **the golden script** (`tests/golden/remediation-script.ps1`) and hostile text;
    - the script **run in PowerShell with stubbed Graph cmdlets**: every block in order, `-WhatIf` changes nothing, stop at the first error, already gone, own account skipped, wrong tenant refused, live last-admin check.
  - `test_remediation_store.py`:
    - planning on completion;
    - **the day-88 snapshot verifies the referrals guest and not the disabled Global Admin**, then a later snapshot verifies the rest;
    - an older snapshot says nothing;
    - break-glass re-planning;
    - the API view with no raw IDs;
    - the script opt-in and its ledger hash;
    - the client header;
    - the CLI.
  - `test_remediation_execute.py` (mocked Graph only):
    - off by default;
    - dry run required;
    - the domain typed back;
    - a changed plan or an old dry run is refused;
    - missing permissions;
    - another tenant;
    - the live Global Admin check;
    - the operator's own account;
    - exactly the planned requests, then verification;
    - stop at the first error (redacted, no token);
    - 404 counts as already gone;
    - throttling is retried;
    - the writer refuses non-allow-listed requests;
    - token claims.
  - Web: format and ledger tests; the Playwright campaign e2e now checks the revocation, the opt-in and the script download; the access-review screen check covers the new section.

**Deviation from BUILD_PLAN (ADR 0014, decision 5):** the plan allows "remove the role or membership, or disable a guest". Revoking a guest's access removes the guest's group membership instead of disabling the account. Disabling would need `User.ReadWrite.All`, which the remediation app should never hold, and a review decides on a grant, not on an account.

**Known gaps**
- The PowerShell tests skip when neither `pwsh` nor Windows PowerShell is installed. GitHub's Ubuntu runners have `pwsh`, and Daniel's machine has Windows PowerShell 5.1.
- Nothing has been run against a real tenant. Direct execution and the script are exercised only against mocks and stubs; Phase 14 runs the script against the lab.
- The script's live Global Administrator check counts direct assignments. The plan's check, made before the script is written, also covers Global Administrators through a group and disabled accounts.

### Phase 12: Continuous collection and alerts (2026-11-30)

**Delivered**
- **Collector** `collectors/Invoke-AdjudicatorCollection.ps1` (Windows PowerShell 5.1 and PowerShell 7):
  - `Invoke-Maester -OutputJsonFile … -NonInteractive` and/or `Invoke-SCuBA -OutPath … -Quiet` (the newest `ScubaResults*.json`), or `-ResultFile` for an existing file;
  - multipart upload with `System.Net.Http`, no redirects;
  - the token comes from a DPAPI `Export-Clixml` file or `ADJ_INGEST_TOKEN` and is never printed;
  - HTTPS is required except to loopback; it stops at the first failure.
- **Ingest tokens:**
  - migration 0007; `adj_ingest_<lookup>_<secret>` stored as an Argon2 hash; `runs:write` for one tenant;
  - shown once, revocable, and creation and revocation are ledgered;
  - `POST /api/ingest/runs`; any other path with an ingest token gets 403.
- **Owner sign-in** (`ADJ_REQUIRE_LOGIN`, off by default):
  - `adj owner set-password` (ledgered; it signs everyone out);
  - Argon2id; server-side sessions (only the hash is stored; 12 h, 2 h idle);
  - strict cookies and a CSRF token on writes;
  - a new session on every sign-in;
  - a throttle of 5 per client and 50 overall per 15 minutes;
  - `adj serve` refuses a non-loopback host without sign-in (the container passes `--published-on-loopback`).
- **Alerts:**
  - generic JSON and Teams (Workflows, Adaptive Card 1.2);
  - kinds: privileged grants since the last covering review, drift (7 days), stale rulings, overdue reviews, credentials expiring within 30 days;
  - sent once per channel, as one digest; a failure marks nothing;
  - "Send test", plus a dry-run "Current alerts" list;
  - the URL is never returned, logged or ledgered;
  - dispatch runs after imports (web and ingest), identity collect or import, `adj alerts run`, and `POST /api/alerts/dispatch`.
- **Web:**
  - sign-in page, 401 redirect, CSRF header on writes, Sign out;
  - Setup → Collection (token shown once, revoke, collector command) and Setup → Alerts (current alerts, channels, test, add/remove);
  - ledger summaries for the new entry types.
- **Docs:** ADR 0015, `docs/collection.md` (Scheduled Task, cron, GitHub Actions, exposing safely), `docs/alerts.md` (payload schema, Teams setup), threat model (3 assets, 1 trust boundary, 9 STRIDE rows), `.env.example`, CHANGELOG.
- **Example:** `examples/github-actions/collect.yml` (OIDC, no client secret).

**Tests**
- `test_auth.py` (19): CSRF, session fixation, re-sign-in, rate limit, wrong username, idle expiry, cookie flags, serve guard, off by default.
- `test_ingest.py` (12): shown once, hashed, tenant scope, cross-tenant file, revoked, **an ingest token can't read anything** (with and without sign-in), the real collector script against a live local API, and the GitHub Actions example uses OIDC.
- `test_alerts.py` (15), against a mock webhook server on 127.0.0.1: delivered once, retried after failure, no redirects, an unreachable URL never leaks, test send, dry run, no raw identities, the day-70 Global Admin alert.
- Pester 5.7.1 (17 tests) with mocked `Invoke-Maester` / `Invoke-SCuBA`. They run in a new CI job on Windows PowerShell 5.1 and PowerShell 7 (`windows-latest`) and in `check.ps1` / `check.sh`. Pester is downloaded once into `.tools/` and checked against a pinned SHA-256.
- Playwright: Collection and Alerts screens (axe, both viewports) and `collection.spec.ts` (token shown once and revoked; a bad webhook URL refused; a failed test explained; the URL never shown again).

**Dependencies:** `argon2-cffi==25.1.0` (Argon2id hashing).

**Known gaps**
- The sign-in throttle is in memory, for one process: a restart clears it.
- Teams delivery is tested against a local mock that accepts the documented envelope, not against a real Workflows webhook.
- The collector has not run real Maester or ScubaGear (that's Phase 14); its upload has been exercised for real against a local API.

### Release v1.1.0: "Excommunicado" (2026-11-30)

**Delivered**
- CHANGELOG `v1.1.0` section with highlights, and versions bumped to 1.1.0 (API, web, branding).
- README: an Excommunicado section (the problem it solves, identity snapshots, access reviews, excommunication, collection and alerts, coverage), an updated security model and links to the new docs.
- `docs/excommunicado.gif` (7 frames): the day-70 Global Admin alert → the coverage gap → a new privileged-roles review → revoke → completed with revocations pending → the day-95 snapshot verifies both → the ledger.
  - The frames come from `npm run release-gif` (`e2e/release-gif.spec.ts`, its own Playwright project, not part of `test:e2e`).
  - The day-95 snapshot is derived in code from the day-88 recording, minus two Global Administrator assignments (`scripts/demo/later_snapshot.py`; refuses any non-demo tenant; tested by `test_release_demo.py`). The demo itself is unchanged.
- Sample writ regenerated: period coverage and the access review as PR.AA-05 evidence; key ID `225b6e0849af2b32`, ledger entries 1–185.
- Screenshots regenerated at v1.1.0. `docs/development.md` documents the GIF steps.

**Merged:** PR #48 (squash, `b005441`). CI and CodeQL were green on the first run. Tagged `v1.1.0` (annotated) and published the GitHub release "v1.1.0: Excommunicado". The notes lead with Excommunicado and the GIF; `excommunicado.gif` and the sample writ are attached.

### Phase 12B: Brand, live site and launch polish (2026-11-30)

Inserted before Phase 13 at Daniel's request. It brings the site and README parts of Phase 15 forward; Phase 15 keeps the docs site, `SECURITY.md` and the threat model. See ADR 0016.

**Delivered**
- **Licence:** MIT (`LICENSE`, `pyproject.toml`, `package.json`, README badge).
- **Brand kit** (`docs/brand/`):
  - original wax-seal mark with three chain links, a mono variant and the cut Excommunicado sub-mark;
  - Cormorant Garamond wordmark and lockups, favicons and the 1280×640 social preview;
  - `brand.md`.

  Generated by `scripts/brand/` (fontTools and brotli, dev-only, pinned). The web app's sidebar mark and icons use the seal.
- **Website** (`site/`): static HTML and CSS, self-hosted OFL fonts with their licences, and a strict CSP. Dark by default with a light toggle.
  - The ticker version and the "Measured, not claimed" numbers come from `scripts/site/measure.py` at build time, linked to the commit.
  - Those numbers: 545 API tests, 41 e2e, 82 web unit, 17 Pester, 513 controls, and the sample writ verified in about 0.4 s.
- **Live demo** (`/demo/`): the real web app as a static export (`ADJ_STATIC_DEMO=1`).
  - It replays 1,297 API responses recorded by `e2e/record-demo.spec.ts` from a seeded API: PostgreSQL in CI, under libfaketime at `ADJ_DEMO_NOW`.
  - Writes are disabled with a note, the banner says "Fictional data · read-only demo", and no request leaves the origin.
  - The CSP hashes Next's inline scripts.
- **Sample writ page** (`/sample-writ/`): the report, the zip, verify steps, the key ID and the build's own verify output.
- **Pages workflow:**
  - builds and checks on PRs, deploys from `main`;
  - SHA-pinned actions, `persist-credentials: false`, `pages: write` and `id-token: write` only on the deploy job;
  - Pages enabled with `gh api` (build type "workflow").
- **Checks:**
  - `check_links.py` (474 internal links and anchors);
  - `check_markdown_links.py` (README and docs);
  - `check_fictional.py` (no email outside the fictional domains, no `onmicrosoft.com` domain, only the Harbourline tenant);
  - `npm run test:site` (15 tests): axe WCAG 2.2 A/AA plus best practice with zero violations on the landing page (dark, light, phone), the sample writ and the demo overview, plus no console errors (which includes CSP blocks), same-origin requests only, the keyboard skip link, and every main demo screen.
- **README** overhaul. The detail moved to `docs/features.md`. Screenshots regenerated with the new mark.
- **Fix:** the overview's drift table had the same landmark name as its section (axe best-practice `landmark-unique`).

**Local check:**
- `check.sh` green: ruff, mypy, 542 passed / 3 skipped, bandit, pip-audit, eslint, 82 web unit tests, build, npm audit.
- PostgreSQL migration test passed.
- Playwright e2e: 41 passed. Screenshots: 32 passed. Site: 15 passed.

**Known gaps**
- Accessibility is checked with axe in Playwright, not Lighthouse. It is stricter (zero violations at any impact, best practices included) but not a Lighthouse score.
- The demo answers only recorded requests. Other "View as of" dates, other diff baselines and checks search show a plain "isn't recorded in the read-only demo" message.
- The release GIF still shows the old sidebar initial; it is the v1.1.0 recording and stays as it was.
- Locally, the recorder uses the real clock; only CI starts the API's clock at `ADJ_DEMO_NOW`.

**Merged:**
- PR #50, squashed as `5dfeaa8`. CI and the site build were green.
- I merged before noticing that CodeQL's results check had flagged 2 new high alerts: a regex HTML filter in `build_site.py` and an unanchored URL regex in a test. PR #51 fixed both; there are no open high alerts on it.
- The first Pages deploy succeeded. Every live URL returned 200, and a browser pass over the live landing page, sample writ and 7 demo screens (plus in-app navigation) showed no console errors and no requests leaving the origin.
- The repository metadata (description, homepage, 20 topics) was set with `gh repo edit`.

### Release v1.1.1: "Brand and live demo" (2026-11-30)
- CHANGELOG `v1.1.1`, with versions bumped to 1.1.1 (API, web, branding) and the screenshots regenerated.
- Tagged `v1.1.1` and published the GitHub release, with the social preview and the sample writ attached.
- **Waiting on Daniel:** upload `docs/brand/social-preview.png` in Settings → General → Social preview. GitHub has no API for it.

## Roadmap log

### v2 M0: Roadmap mode (2026-12-12)

**Delivered**
- `docs/roadmap/ROADMAP.md` (v2–v10 outlines, competitive landscape checked 2026-12-12, roadmap and machine rules) and `docs/roadmap/v2-plan.md`.
- `CLAUDE.md`: roadmap mode and machine rules. `BUILD_PLAN.md`: Phases 13–16 marked as folded into the roadmap.

**Baseline before v2:** API 535 passed / 10 skipped (SQLite) and 536 passed / 9 skipped (PostgreSQL); web 82 passed.


### v2 M1: Prowler importer (2026-12-12)

**Delivered:** parser `prowler-ocsf-1` (Prowler 5.x JSON-OCSF, M365 provider), roll-up per check, muted findings as the owner's omission, migration 0008 (tool `prowler`), 115 Prowler → CIS 7.0 curated mappings (IDs only), the optional-sources rule (Prowler checks count only once a tenant has a Prowler run), `-Tool Prowler|All` in the collector. ADR 0017. Merged as PR #54.

**Known gaps:** none against the M1 criteria. Pester can't run in the cloud build machine (PowerShell Gallery isn't reachable there); CI runs it.

### v2 M2: Current scanner versions (2026-12-13)

**Delivered:** Maester multi-tenant reports (`Merge-MtMaesterResult`) import as one run per tenant from one stored file; uploads into a chosen tenant and ingest tokens take only that tenant's run; refusals for duplicate or ID-less tenants. Supported-versions table in `docs/importing.md`, generated from the contract fixtures and checked by a test. ScubaGear 2.0 (all seven products, including Power BI) was already covered by the v1 contract fixture. ADR 0018.

**Process note:** from M2 on, milestones are merged without a pull request: the branch is pushed, CI is started on it with `workflow_dispatch`, and the branch is squash-merged into `main` once every job is green. The GitHub connection used by the cloud build session appends a "Generated by" footer to any PR description it writes, which Daniel doesn't want, so PRs are avoided. The PR descriptions of #53 and #54 still carry that footer and can be edited on GitHub.

### v2 M3: Microsoft TCM collector (2026-12-13)

**Delivered:** `adj collect tcm` (read-only Graph collector for TCM monitors, baselines, monitoring results and drifts; certificate or device code; GET only, tested). Parser `tcm-1` (one result per baselined resource type). `config_drifts` and `tcm_monitors` tables (migration 0009) keep every drift after Microsoft deletes it, with ledger entries for drift opened, fixed, gone and baseline changed. `GET /api/tcm/drifts`; a Drift page in the Evidence group; 12 curated NIST CSF 2.0 mappings; TCM as an optional source. Fictional fixtures in `fixtures/harbourline-tcm/`, imported by the demo seed. ADR 0019, `docs/tcm.md`, a `docs/graph-permissions.md` row.

**Known gaps:** collection is periodic, so a drift opened and fixed between collections is missed (documented). No CIS or SCuBA mappings for TCM resource types yet. Nothing run against a real tenant (Waiting on Daniel).

### v2 M4: Multi-tenant portfolio (2026-12-13)

**Delivered:** `GET /api/portfolio` and a Portfolio screen (attention lines, statuses per framework, source ages with a 7-day quiet flag, active drift, unreviewed privileged grants, last writ; unknown shown as unknown). A tenant switcher in the top bar with an "All tenants" option; `apiJson` adds the chosen `tenantId` to every tenant-scoped call; `?tenant=` links. API default without `tenantId` is the first tenant by name. Isolation test across 11 tenant-scoped reads. Two new fictional tenants (Larchmont Legal, Ostrander Precision) from `scripts/fixtures/generate_portfolio.py`, seeded by `adj demo seed`; the demo recorder records every tenant. One ledger chain kept (verify 0.8 s on the three-tenant demo). ADR 0020.

**Known gaps:** no writ schedules, so the portfolio shows the last writ rather than the next one due. Per-tenant demo recordings cover controls for NIST CSF 2.0 and CIS only. Choosing a tenant is a browser preference, not a permission.

### v2 M5: Witness agreement (2026-12-13)

**Delivered:** the Conflicting status (pure logic in `status.py`: `find_disagreement`, `control_disagreements`, precedence Excepted > uncontradicted Failing > Conflicting). Witness groups in `catalogs/witnesses/witnesses.yaml` (3 groups, sourced; `not_equivalent` near misses; validated loader in `witnesses.py`). Dockets, timelines, writs, overview and portfolio use it. Witnesses panel data on the control detail; `GET /api/witnesses/disagreements` (JSON and CSV, CSV-injection safe); a Disagreements screen. Ostrander's story now ends with a live disagreement (CIS 5.2.2.1). Exhaustive status test over 512 witness combinations plus Hypothesis symmetry tests. Fix: optional sources count per check, and TCM `microsoft.aad.*` types are normalised to `microsoft.entra.*` (TCM curated mappings 12 → 8). ADR 0021.

**Known gaps:** only three witness groups; more need sourced evidence per tool. The report uses the default freshness window rather than each control's own.

### v2 bars and release (2026-12-13)

**Delivered:** fuzzing for the Maester multi-tenant and TCM parsers; the TCM story test verifies the signed ledger and stored collections; the year benchmark (`scripts/bench/import_year.py`, `docs/benchmarks.md`: 3,285 runs in 55 s on SQLite, 66 s on PostgreSQL; verify 0.8 s; targets 180 s and 5 s); screenshots of the portfolio, a Conflicting control, drift and disagreements, regenerated by `.github/workflows/screenshots.yml` (push a `screenshots/*` branch, or run it by hand; it commits as Daniel); `.github/workflows/release.yml` publishes a release when a `v*.*.*` tag is pushed, from `docs/releases/<tag>.md`; README, features, site; versions 2.0.0. All CI green on c825091.

**Process note:** this session's GitHub connection refuses tag pushes, and creating the tag through the API was blocked, so the v2.0.0 tag is left for Daniel (one command, in "Waiting on Daniel"). Releases from here on follow the same path: everything on `main`, then Daniel pushes the tag.

### v3 M0: Plan and Maester 3.0 (2026-12-13)

**Delivered:** `docs/roadmap/v3-plan.md` (weaknesses W0–W6, a competition re-check with sources, milestones M0–M6, bars). Maester parser `maester-2`: families (3.0 `ParentId`) and repeated IDs (2.x) roll up to one result with the worst outcome and every instance in the detail; `NotRun` rows don't count; `NotApplicable` skips are not applicable. A Maester 3.0 contract fixture from the 3.0.0 converter; supported-versions table regenerated. Check titles scrubbed of UPNs/emails and GUIDs on import. ADR 0022.

**Known gaps:** runs imported before `maester-2` keep their old outcomes (re-import into a fresh database to correct them). Maester 3.0 native (non-Pester) rows are parsed like Pester rows; no fixture exercises one yet.

### v3 M1: Merkle checkpoints (2026-12-13)

**Delivered:** `merkle.py` (RFC 9162 §2.1 tree, inclusion and consistency proofs and their verification, pure), with exhaustive small-size and Hypothesis tamper tests. `checkpoints.py`: a checkpoint is a `ledger.checkpoint` entry with tree size and root; inclusion and consistency proofs from the database; `verify_entries` recomputes every checkpoint root (a validly signed but wrong checkpoint fails). CLI `adj ledger checkpoint|proof`, API routes, a Checkpoints panel on the Ledger screen, and the demo seed ends with a checkpoint. ADR 0023 (deviation: no automatic checkpoint per import; at writ export from M3 instead).

**Known gaps:** checkpoints aren't independently timestamped yet (M2). Proof generation rebuilds the tree from the database each time (fast at this scale; measured in the v3 bars).

### v3 M2: Independent timestamps (2026-12-13)

**Delivered:** `der.py` (bounded DER reader/writer, standard library), `timestamps.py` (TimeStampReq, TimeStampResp parsing, full offline verification: imprint, nonce, signed attributes, ESS binding, RSA/ECDSA/Ed25519 signature, time-stamping EKU, validity at genTime, chain to configured roots), `timestamping.py` (timestamp a checkpoint, verify every stored token), `demo_tsa.py` (fictional in-process TSA). CLI `adj ledger timestamp|verify-timestamps`, `POST /api/ledger/timestamps`, timestamps in `GET /api/ledger/checkpoints`, the Ledger screen's **Get a timestamp** (only with a TSA set). Settings `ADJ_TSA_URL`, `ADJ_TSA_ROOTS`, `ADJ_TSA_TIMEOUT_SECONDS`. The demo seed timestamps its checkpoint with the fictional TSA. Cross-checked locally against real Sigstore-staging and IdenTrust tokens. ADR 0024, `docs/timestamps.md`, threat model boundary 7.

**Known gaps:** SHA-256 imprints only; no RSASSA-PSS; no revocation checking of TSA certificates (validity at genTime and the chain only).

### v3 M3: Writs that verify themselves (2026-12-13)

**Delivered:** writ format `adjudicator-writ/2`. Export makes (or reuses) a checkpoint, then the writ carries only this tenant's and tenant-less entries, each with an RFC 9162 inclusion proof; `ledger/checkpoint.json` (the checkpoint and its timestamp record) and `ledger/timestamp.tst` when timestamped. With `ADJ_TSA_URL` set, export timestamps the checkpoint (a failed TSA leaves the writ untimestamped). `merkle.Tree` (memoised roots, one proof per entry). `verify.py` verifies `/1` and `/2` (proofs, checkpoint, timestamp imprint; OpenSSL command in the README, checked against demo tokens) and now splits lines on `\n` only. `verify.html`: the same checks in a browser (zip reader, Web Crypto Ed25519, canonical JSON that keeps number lexemes), CSP pinned to hashes by `scripts/writ/pin_verify_html_csp.py`, in every writ and on the site at `/verify/`. Agreement tests: `tests/test_writ_proofs.py` (Node harness `scripts/writ/verify_html_node.mjs`) and `apps/web/site-e2e/verify.spec.ts` (Chromium, tampered copies from `scripts/writ/tamper_cases.py`; passed locally in Chrome). Sample writ regenerated (key `64775bdddf4a223c`, timestamped by the fictional demo TSA, its public root in `docs/sample-writ/demo-tsa-root.pem`); the v1 sample is kept in `fixtures/contract/writ/v1/`. ADR 0025.

**Known gaps:** `verify.py` and `verify.html` check that the token names the checkpoint, not the TSA's signature (OpenSSL does that). The browser verifier needs Ed25519 in Web Crypto.

### v3 M4: OSCAL out (2026-12-13)

**Delivered:** `oscal_export.py` (pure): OSCAL 1.2.3 Assessment Results (finding per control with the status mapped without overclaiming and Adjudicator's status as namespaced props, observation per mapped check and per document, back-matter evidence resources with SHA-256 of the writ's files) and POA&M (open risks for Failing/Partial/Conflicting, active exceptions as `deviation-approved` with deadlines; none when nothing is open). In every writ under `oscal/` (signed), plus `adj export oscal`, `GET /api/writs/oscal` and OSCAL links on the Writs screen. Official schemas vendored in `fixtures/oscal/schema/1.2.3/` (assessment-results, poam, catalog, profile, mapping) with provenance; `tests/oscal_schema.py` validates with `jsonschema` 4.26.0 (new dev dependency). Sample writ regenerated (key `368636294c3e4881`) with sample OSCAL files beside it. pytest bumped to 9.0.3 (PYSEC-2026-1845). ADR 0026, `docs/oscal.md`.

**Known gaps:** control IDs aren't bound to an OSCAL catalog until M5; no Metaschema-level (oscal-cli) validation, only the JSON schemas plus our own reference checks.

### v3 M5: OSCAL in, and crosswalks (2026-12-13)

**Delivered:** `oscal_import.py` (pure: OSCAL catalog → framework, profile selection, mapping collection → pairs) and `oscal_store.py` (store a catalog as a framework with a `catalog.imported` entry; store crosswalk pairs; derive mappings). Migration 0010: mapping origin `derived` and `crosswalk_pairs`. Derived mappings are recomputed after crosswalk imports, mapping decisions, owner mappings and catalog syncs; one hop; a person's decision on a derived mapping sticks. CLI `adj catalog import-oscal|import-crosswalk|derive`; the web shows "Derived (crosswalk)". Fixtures: NIST's CSF 2.0 OSCAL catalog (oscal-content f0de6d8) and fictional example catalog/profile/mapping, all schema-valid. Checked by hand against NIST's SP 800-53 rev5.2.0: 1,014 controls; baselines 149/287/370/96. Fixed RC.RP-06's "incident- related" in the shipped CSF catalog and the extractor. ADR 0027.

**Known gaps:** no API or web screen for importing catalogs or crosswalks yet (CLI only). NIST's CSF↔800-53 crosswalk isn't shipped or converted (see "Waiting on Daniel" item 4).

### v3 M6: Evidence request lists (2026-12-13)

**Delivered:** migration 0011 (`request_lists`, `evidence_requests`, `request_links`); `request_lists.py` (parse CSV/XLSX with header detection and Excel dates via the shared hardened reader `review_sheets.read_table`; deterministic suggestions; decisions and owner links, ledgered as `requests.imported`/`request.decided`; Provided/Partial/Missing computed at a moment; CSV/XLSX export via new `write_table_csv`/`write_table_xlsx`). API `/api/requests` (list, import, detail with `?at=`, decide, link, export). CLI `adj requests import|show|export`. Web **Requests** screen (import form, list picker, per-request status and approve/reject), recorded in the static demo and checked on the site. Writs carry answered lists (`requests/`, `requests.json`) and a summary section. Demo `seed_requests` (fictional list in `fixtures/harbourline-requests/`): 2 provided, 1 partial, 3 missing at the demo's date. Compose CI ledger range widened for the extra entries. ADR 0028, `docs/requests.md`.

**Known gaps:** linking a non-suggested control or document is API/CLI only. No due-date reminders.

### v3 bars and release (2026-12-13)

**Delivered:** every v3 bar. Merkle, checkpoint, proof and timestamp tamper tests (M1–M3); `verify.html` matches `verify.py` on the sample writ and tampered copies in Chromium in CI (site check) and on 14 cases under Node in pytest; every OSCAL export validated against the official 1.2.3 schemas; a writ for one tenant contains no other tenant's entries (test); the year benchmark with checkpoints, proofs, timestamps and a 90-day writ (`docs/benchmarks.md`); README, site ("Verify in your browser"), features, release screenshots (Requests, ledger with checkpoints) and the sample writ (key `c5c6462857bb30c6`, with an answered request list) show v3. Writs now include every request list of the tenant. Versions 3.0.0; `docs/releases/v3.0.0.md`.

### v4 M0 (part 1): plan (2026-12-13)

**Delivered:** `docs/roadmap/v4-plan.md`: weaknesses W1–W6 (flat grants, apps as second-class identities, unranked queues, no SoD rules, no review-quality evidence, small fixtures), a competition re-check with sources (BloodHound CE v8, EntraFalcon, QAZPT, Entra ID Governance licensing, the Entra Permissions Management retirement), milestones M0–M5, bars and out of scope. All v4 work is read-only analysis of existing snapshots: no new Graph permissions.

### v4 M0 (part 2): a 2,000-identity fictional tenant (2026-12-13)

**Delivered:** `scripts/fixtures/generate_pemberton.py` builds Pemberton Logistics (fictional) in memory (1,852 members, 150 guests, 291 groups with nesting and four role-assignable groups, 151 service principals and 120 app registrations, active and PIM-eligible roles, an E5 licence) and records it through the real collector using `generate_identity.py`'s fake Graph (which now serves PIM eligibility when a state provides it; Harbourline's output is unchanged). `fixtures/pemberton-identity/expected.json` lists 16 tier-0 holders across 10 planted routes, 9 decoys and 4 SoD cases. Tests: deterministic regeneration, a complete replay with PIM, every expected name exists; storing the snapshot takes under a second on SQLite.

### v4 M1: Workload identities (2026-12-13)

**Delivered:** `workload.py` (pure: named levels and findings per service principal; tier-0-equivalent permissions with sources), `workload_store.py` (inputs from a stored snapshot), `GET /api/identity/snapshots/{id}/workloads`, the **Workload identities** screen (Excommunicado section; recorded in the static demo and screenshots), `identity/workloads.json` and a summary section in writs. The normaliser keeps credential start dates and `homeTenant`. Tests: every rule, Pemberton's three planted tier-0 apps are exactly the Critical ones, the API, and the writ. ADR 0029, `docs/workloads.md`.

**Known gaps:** no service principal sign-in data (usage unknown); federated identity credentials aren't collected yet.

### v4 M2: Paths to tier 0 (2026-12-13)

**Delivered:** `tier0_paths.py` (pure: graph of member of / owner of / owns app / can act as edges, breadth-first from tier-0 targets, shortest route per principal), `tier0_store.py` (graph from a stored snapshot; `grant_routes` for reviews), `GET /api/identity/snapshots/{id}/tier0` (JSON or CSV), the **Paths to tier 0** screen (Excommunicado section; in the static demo and screenshots), and the `tier0_path` review recommendation. Tests: Pemberton's 16 planted holders found exactly with no decoys, nested groups, cycles, scoped roles ignored, app control, API and CSV, and campaign items flagged. ADR 0030, `docs/tier0.md`.

**Known gaps:** shortest route only per principal (the review hook catches every grant on any route); no Azure resource or on-premises paths; app-scoped admin roles ignored.

### v4 M3: Separation-of-duties rules as data (2026-12-13)

**Delivered:** `sod.py` (pure: TOML rule loading with specific errors, matching through nested groups and group-held roles, expectation checks), `sod_store.py`, `sod_fixtures.py` (replays a fixture into a throwaway database), built-in rules `catalogs/sod/entra.toml` (SOD-ENTRA-01, -02), example tenant rules `fixtures/pemberton-sod/sod-rules.toml`, `adj sod list|test`, `GET /api/identity/snapshots/{id}/sod`, the **Separation of duties** screen, the `sod_conflict` review recommendation, and `identity/sod.json` + `identity/tier0.json` in writs with summary sections. ADR 0031, `docs/sod.md`. M2 and M3 were merged to `main` as one commit because they share the review and writ wiring.

**Known gaps:** no SoD for entitlement-management access packages or Azure roles; rule edits aren't ledgered (they're files under version control or the data folder).

### v4 M4: Risk-ranked reviews (2026-12-13)

**Delivered:** `risk.py` (pure: points per named reason, levels High ≥ 6 / Elevated 3–5 / Routine, break-glass override, unknown sign-in never counted), risk frozen in each review item's facts, queue ordered by level then points, a Risk column in reviewer sheets (optional on import, so older sheets still import), the level and reasons on the review screen, `risk_labels.py` and `fixtures/pemberton-identity/review-labels.json` (written by the fixture generator from its story), and `tests/test_risk_labels.py`, which checks the published table in `docs/risk.md` (6,611 items; precision 98.8 %, recall 100 %). The SoD example rules moved to `fixtures/pemberton-sod/` and the generator now replaces only its own files. ADR 0032.

**Known gaps:** labels for disabled and idle accounts use the same facts as the rules; no per-tenant point overrides.

### v4 M5: Review-quality evidence (2026-12-13)

**Delivered:** `review_quality.py` (pure: per-reviewer counts, pace from one-at-a-time app decisions, flags `all_kept`, `fast`, `mostly_bulk`, `high_risk_kept_in_bulk`, possible rubber stamp, keep streaks), `review_quality_store.py` (decisions from `review.decided` ledger entries, which now carry `decidedAt`; streaks from earlier completed reviews), `GET /api/access/campaigns/{id}/quality`, `POST …/delegate` and `POST …/reminders` (ledger types `campaign.delegated`, `campaign.reminded`), the Review quality panel, delegation and reminders on the review screen, report schema `adjudicator.access-review.v2` (risk per item and the quality summary, redacted), and an Access reviews section in the writ summary. ADR 0033, `docs/review-quality.md`.

**Known gaps:** reminders are recorded, not sent; thresholds aren't configurable per tenant.

**CI note (M2/M3):** the `sod-mobile` screen check failed three times on the same 2-pixel overflow. CLAUDE.md says to stop and ask after three failures on one issue, but Daniel asked for no stops in this build, so it was investigated instead: the mobile top bar's right-hand group (tenant switcher, version) was being squeezed by the longest section label so far and spilled past the edge with CI's fallback font. Fixed in the context bar; local measurement now leaves 16 px spare.

### v4 bars and release (2026-12-13)

**Delivered:** every v4 bar. The 2,000-identity Pemberton tenant snapshots, ranks and renders within the documented targets on SQLite and PostgreSQL (`scripts/bench/identity_2k.py`, `npm run bench:review`; `docs/benchmarks.md`); every planted tier-0 route and SoD combination is found and no decoy (tests); risk-ranking precision 98.8 % and recall 100 % on the labelled set, published in `docs/risk.md` and checked by a test; every SoD rule passes `adj sod test` (in the suite); the read-only Graph permission set is pinned by a test (unchanged since v3); README (v4 section, numbers), features, site and release notes show paths to tier 0 and the risk-ranked queue; the sample writ is regenerated with `identity/` analysis and review quality (key `67894f135772fd0e`, 38 files, verifies in 91 ms). Versions 4.0.0; `docs/releases/v4.0.0.md`.

### v5 plan (2026-12-13)

**Delivered:** `docs/roadmap/v5-plan.md`: weaknesses W1–W5 (only other people's checks, Conditional Access seen second-hand, no Secure Score history or authentication methods policy, configuration only in the database, policy documents that don't age), a competition re-check with sources (Maester custom tests, Microsoft Zero Trust Assessment, ConditionalAccessIQ, idPowerToys, CISO Assistant), the Graph facts behind the three new read permissions (`Policy.Read.All`, `Policy.Read.AuthenticationMethod`, `SecurityEvents.Read.All`, checked 2026-12-13), milestones M0–M4, bars and out of scope. Granting the new permissions will be Daniel's step; everything is built on fictional recorded responses first.

### v5 M0: Custom checks as data (2026-12-13)

**Delivered:** `checks.py` (pure: TOML loading with specific errors, a closed operator set, select/forbid/require/min_count with unknowns, mandatory cases, the run document), `checks_store.py` (grant and principal records from a snapshot, including break-glass and tier-0 facts; owner mappings for the tenant's own checks), `parsers/checks.py` and the tool `checks` (migration 0012; labels in the API and web), built-in checks `catalogs/checks/entra.toml` (CHK-ENTRA-01 to 03) syncing as curated mappings, `adj checks list|test|run`. ADR 0034, `docs/checks.md`.

**Known gaps:** checks run from the CLI only (no screen yet; results show on Runs and dockets); targets are identity records until M1 adds Conditional Access.

### v5 M1: Conditional Access snapshots and diffs (2026-12-13)

**Delivered:** `ca_collect.py` (read-only; `Policy.Read.All`), `conditional_access.py` (pure: normalise from the documented schema, render in plain English, diff), `ca_store.py` (resolve IDs through the latest identity snapshot, redact, dedupe, ledger `ca.snapshot`), migration 0013 (`ca_snapshots`), `adj collect ca`, `adj ca import|show`, `GET /api/ca`, the Conditional Access screen, the `ca_policies` check target with CHK-CA-01/02, the writ file and summary section, a fictional fixture (`fixtures/harbourline-ca`, `scripts/fixtures/write_ca_fixtures.py`) seeded in the demo, and the permission documented and pinned. ADR 0035, `docs/conditional-access.md`. The compose CI's ledger range widened to 190–229 entries for the new demo entries.

**Known gaps:** named locations and authentication strengths aren't diffed on their own (only as policies refer to them); the authentication strength's name relies on Graph returning it inline (assumption, ADR 0035).

### v5 M2: Sign-in methods and Secure Score (2026-12-13)
- Delivered: `posture.py` (pure: normalise, render, diff, score handling), `posture_collect.py` (two read-only collectors, 403 names the permission), `posture_store.py`, migration 0014, ledger types `auth_methods.snapshot` and `secure_score.recorded`, `GET /api/posture`, `adj collect auth-methods|secure-score`, `adj posture import`, writ file and summary section, check target `auth_methods` with CHK-AM-01, demo fixtures (150 score days; SMS off on 30 October), the Sign-in methods screen. ADR 0036, docs/posture.md.
- Tests: tests/test_posture.py; permissions pinned in tests/test_v4_bars.py; count tests updated (+2 mappings).
- Known gaps: Graph shapes are from documentation and fictional recordings; nothing was run against a tenant.

### v5 M3: Evidence as code (2026-12-17)
- Delivered: `policy_repo.py` (pure: read, validate, canonical render, plain-English diff), `policy_git.py` (read-only Git with fixed arguments), `policy_store.py` (current state, plan, one-transaction sync, drift, writ view), migration 0015 (`policy_syncs`, `exceptions.policy_key`), ledger types `policy.synced` and `exception.ended`, `dockets.end_exception`, `adj policy export|plan|sync|drift`, `GET /api/policy`, the Policy repository screen, writ file `configuration/policy-repository.json` and summary section, demo story (fixtures/harbourline-policy). ADR 0037, docs/policy-repository.md.
- Tests: tests/test_policy_repository.py (round trip byte for byte, refusal of uncommitted changes, problems stop a sync, nothing deleted, drift, demo, API, writ, CLI).
- Known gaps: the screen is read-only (syncing is a CLI step by design); separation-of-duties `expect` blocks are checked by `adj sod test`, not by `plan`.

### v5 M4: Policy documents with review cadences (2026-12-17)
- Delivered: `documents.py` (pure: cadences, states), `documents_store.py` (register, review, evidence for dockets and timelines, reminders, writ view), migration 0016, ledger types `document.registered` and `document.reviewed`, the Stale rule for overdue documents in `status.compute_status`, alert kind `document_review`, `GET/POST /api/documents`, `adj documents list|review`, the Policy documents screen, writ file `documents/policy-documents.json`, demo documents (fixtures/harbourline-documents). ADR 0038, docs/documents.md.
- Known gaps: documents aren't in the policy repository yet; no file upload on the document itself (files attach to controls as before).

### v5.0.0 "Rules of the Table" (2026-12-17)
- Every v5 bar: built-in and sample checks pass their cases (`adj checks test` in the suite) and every separation-of-duties rule passes `adj sod test`; CA rendering and diff golden tests cover the documented schema and a fixture with known changes gives exactly the expected lines; the three new permissions are documented, read-only and pinned by a test, nothing else added; `adj policy sync` round trip is byte for byte and a UI change shows as drift; the demo keeps 150 days of Secure Score with Microsoft's own number; README, features, site, demo, release notes and screenshots show custom checks, a CA diff, the policy repository and policy documents.
- Sample writ regenerated: key `30e9e8df6e5f82aa`, 42 files, 222 entries with proofs, verifies in 91 ms; timestamp checked with OpenSSL.
- Versions 5.0.0; `docs/releases/v5.0.0.md`. Fixed along the way: the runs screen test now reads the overview as of the demo's last day (its 30-day drift window had emptied as time passed); `semver` 7.8.6 for GHSA-rfgr-cjwv-66j6.
