# CLAUDE.md: operating rules for building Adjudicator + Excommunicado

> **Roadmap mode (since v1.1.1).** The phase plan in `BUILD_PLAN.md` is complete through Phase 12B; Phases 13–16 are folded into the roadmap (v7 and v9). New work follows `docs/roadmap/ROADMAP.md` and the current `docs/roadmap/vN-plan.md`, under the rules in "Roadmap mode" and "Machine rules" below. Where this file mentions phases, read "milestones".

You are rebuilding this repository (formerly The Continental) into **Adjudicator**, with its access-review module **Excommunicado**, from `BUILD_PLAN.md`, autonomously. Read `BUILD_PLAN.md` fully before starting. It is the source of truth; if you must deviate, write an ADR in `docs/adr/` explaining why, then continue.

Daniel builds on **native Windows PowerShell**. Commands in docs and scripts must work there; CI runs on Linux. Provide both where they differ.

## Workflow
- Work **one phase at a time, in order** (Phase 0 first). For each phase:
  1. `git checkout main && git pull`, then create branch `phase-N-short-name`.
  2. Implement in small, logical commits (Conventional Commits: `feat:`, `fix:`, `test:`, `docs:`, `ci:`, `refactor:`, `chore:`).
  3. Run the local check (below). Fix until green.
  4. Push and open a PR titled `Phase N: <name>` whose body lists each acceptance criterion with ✅ and the command or test that proves it.
  5. Wait for CI. If it fails, fix on the same branch. Squash-merge only when CI is green.
  6. Update `docs/progress.md` (phase, date, what was delivered, known gaps), then start the next phase.
- At each release boundary (end of Phases 7, 12, 15, 16 → v1.0, v1.1, v1.2, v1.3): update `CHANGELOG.md`, bump versions, tag `vX.Y.0`, create the GitHub release with notes and screenshots.
- If an acceptance criterion is impossible in this environment, mark it skipped with a pytest marker (or `test.skip`) and a reason, note it in the PR and `docs/progress.md`, and continue. Never drop one silently.
- **Stop and ask Daniel** only if:
  - a step needs a Microsoft tenant, Azure, real credentials or anything that might cost money (Phase 14, app registrations, admin consent and the GitHub repo rename are his);
  - you'd need to delete or reset any Docker volume, database or file you didn't create in this rebuild (especially `continental_postgres_data`);
  - CI has failed 3 times on the same issue;
  - a framework text's licence is unclear.

## Roadmap mode
- **Plan first.** Before the first milestone of version N, commit `docs/roadmap/vN-plan.md` in its own PR: a "Where v(N-1) is weak" table, a competition re-check with sources and dates, milestones, bars, and out of scope.
- **Branches and PRs:** `vN-mK-short-name`, PR title `vN MK: <name>`. The PR body lists every acceptance criterion and bar with the test or command that proves it. One milestone per PR; squash-merge when CI is green.
- **Releases:** `vN.0.0` after the last milestone of version N and its bars; `vN.0.x` for fixes. Each release updates CHANGELOG, README (only what changed), the site, the static demo and the release screenshots.
- **Verify external facts** (API shapes, file formats, permissions, licences) against official documentation before building on them, and cite the source and date in the ADR or plan. Build parsers from documented examples and mark any assumption.
- **Data leaving the machine is opt-in**, documented, and limited to what's stated (hashes for timestamping, redacted data for AI, configured outputs for Sentinel and webhooks).
- **New collectors are read-only.** Anything that needs tenant or Azure setup (TCM service principal, app permissions, Key Vault, Sentinel workspace) is Daniel's step: write the script and docs, add it to "Waiting on Daniel" in `docs/progress.md`, build and test against fictional recorded responses, and continue.

## Machine rules
- Daniel's laptop: Windows 11, 16 GB RAM. When running there, run the local check **sequentially**, never the web build and Playwright at the same time, use only the `adjudicator-test-pg` container, and stop containers you started when a milestone ends. Never stop, remove or use the ports of containers you didn't start (Jackal, Firedoor, Case Zero, Intelliguard and others).
- In a cloud session, use a local PostgreSQL on port 55440 (`ADJ_TEST_POSTGRES_URL=postgresql+psycopg://postgres:x@127.0.0.1:55440/adj_test`) and the repo's `.venv`; the same check applies.
- Keep benchmarks laptop-sized by default, with an env var for bigger runs.
- Before the context fills, update `docs/progress.md` so a fresh session can resume from it alone.

## Local check (must pass before every push)
PowerShell: `./scripts/check.ps1` · bash: `./scripts/check.sh`. Phase 0 creates these scripts and the tooling they call; until then use the existing `pytest` and `npm run test:*` commands. Once Phase 0 lands, the check runs:
```bash
# API (from apps/api)
ruff check . && ruff format --check .
mypy adjudicator
pytest -q
bandit -q -r adjudicator
pip-audit -r requirements.txt
# Web (from apps/web)
npm run lint && npm test && npm run build && npm audit --omit=dev
```
Pin every new dependency exactly, as the repo already does. Prefer the standard library and existing dependencies; every new dependency needs a one-line reason in the PR.

## Git and attribution
- **Do not add Claude, Anthropic or any AI as an author, co-author or contributor.** No `Co-Authored-By` trailers, no "Generated with Claude Code" lines in commits, PR descriptions, README, CHANGELOG, docs or anywhere else.
- Commit with Daniel's configured identity (GitHub noreply email). Never change git config.
- Never force-push `main`. Never rewrite published history or delete existing tags and releases (`v0.1.0`–`v0.3.0` stay as the origin story).
- Never commit `.env`, `data/`, keys, tokens, ingest secrets, real scan output or licensed framework text. Keep `.gitignore` updated.

## Code standards
- **API:** Python 3.12, FastAPI, SQLAlchemy 2, Pydantic v2, Alembic. Type hints everywhere in new code. Business logic (status computation, staleness, ledger, parsers, redaction) lives in pure modules with no FastAPI imports, so it's unit-testable.
- **Web:** Next.js / React / TypeScript / Tailwind as already set up. Follow `docs/product/design-system.md`; don't invent new colours, spacing or components when one exists.
- Statuses are named (Satisfied, Partial, Failing, No evidence, Stale, Excepted; for access reviews: Unreviewed, Current, Stale) with reasons. **No percentage scores**, except measured period coverage as defined in `BUILD_PLAN.md`.
- Days without a run are **unknown**, never assumed passing.
- Keep UI copy short and plain. One sentence of caveat where it matters; details go in `docs/statuses.md`. Every themed term (Ledger, Docket, Ruling, Writ, Excommunicado, Campaign, Excommunication) has a plain-English label beside it.
- Errors shown to users are specific and actionable.
- Tests: unit tests make no network calls. Integration tests may use only localhost services and the deterministic fake AI provider. Keep the existing tests that still apply; delete tests only together with the feature they cover.

## Security and data rules (mandatory)
- **Fictional data only** in fixtures, seeds, screenshots, sample writs and docs: tenant "Harbourline Dental Group (fictional)", domain `harbourline.example`. No real names, UPNs, tenant IDs, object IDs or IPs; recorded Graph responses are fictional. Generated GUIDs must not match any real tenant you've seen.
- Redaction is on by default: UPNs, emails, object IDs and IPs in check details are replaced with stable salted tokens before storage in `details_redacted`. Raw artifacts are never rendered in the UI and are exported only with an explicit opt-in.
- The ledger is append-only. Never add code paths that update or delete ledger rows, including in migrations and tests (tests may tamper with a **copy** to prove detection).
- The signing key is generated locally on first run (`data/keys/`, permissions 0600), never logged, never committed, never sent anywhere. Exports include only the public key.
- Everything binds to `127.0.0.1` by default. Docker Compose ports are published on `127.0.0.1` only.
- Upload handling: size caps, JSON depth limits, safe HTML stripping (no regex on untrusted HTML), safe XLSX parsing (defusedxml), refusal of files that don't match the claimed tool.
- Ingest tokens are shown once, stored hashed (argon2), scoped to one tenant and `runs:write`, revocable and ledgered.
- AI provider: disabled by default; every request needs explicit consent in the UI; send only redacted data for one tenant; validate every citation and excerpt; outputs are suggestions until the owner approves them. The model name comes from config, never hard-coded.
- **Framework licensing:** ship full text only for NIST CSF 2.0 (public domain) and CISA SCuBA (CC0). CIS, SOC 2 and ISO 27001 ship as IDs plus short neutral titles only. Never copy their control text, and never copy any vendor's questionnaire (SIG, CAIQ, etc.); sample questionnaires are written from scratch.
- Never run Maester, ScubaGear or any Graph call against a real tenant yourself. That's Daniel's step (Phase 14). You write the scripts; he runs them.

## Microsoft Graph and remediation rules (Excommunicado; mandatory)
- Collection is **read-only**, with the least-privilege permissions listed in `docs/graph-permissions.md`. Verify each permission against Microsoft's current Graph documentation before listing it, and record why it's needed.
- Auth uses certificates or device-code sign-in. Never client secrets, never stored passwords. Certificates and tokens never go in the repo, logs, the database or exports.
- Data a licence doesn't provide (sign-in activity, PIM) is shown as **unknown** with the reason. Never infer "never signed in" from missing data.
- Remediation is **script-generation by default**. Direct execution exists only behind `ADJ_ENABLE_REMEDIATION=1`, uses a separate write-capable app registration, needs a dry run and a typed tenant-domain confirmation, and is tested only against mocked Graph.
- Guardrails are enforced in code and tested: never remove the last Global Admin; never touch break-glass accounts; never act on the operator's own account; never delete users (remove the role or membership, or disable a guest); stop the batch on the first unexpected error.
- Lab seed and teardown scripts only create or remove objects prefixed `lab-`, and the teardown refuses to touch anything else.
- No remediation or write action is ever exposed through the MCP server, webhooks or the ingest API.
- Never touch Daniel's other repos or local folders (Blink, Fang & Scale, Bomb Squad, Gatehouse, Veil, VMware lab VMs).

## Done means
All acceptance criteria for the phase pass, the global definition of done (`BUILD_PLAN.md` §8) is met, CI is green, the PR is merged, and `docs/progress.md` is updated.
