# Adjudicator + Excommunicado: build plan (rebuild of The Continental)

> Maester and ScubaGear tell you whether your Microsoft 365 tenant is configured correctly **today**.
> **Adjudicator** proves it **was** configured correctly for the whole audit period: tamper-evident, mapped to controls, signed off by a human, and ready to hand to an auditor.
> **Excommunicado**, its access-review module, decides who keeps access: it reviews admins, guests, groups and app permissions from Microsoft Graph, removes what shouldn't be there (with approval), and puts every decision on the record.

This version supersedes the earlier plan without Excommunicado.

This plan turns `danielguillaumont/the-continental` (v0.3.0, a career evidence tracker) into **Adjudicator**, a self-hosted evidence ledger for Microsoft 365 security posture, with **Excommunicado**, an Entra access-review module, built on top. It reuses the Continental's engine (requirements → evidence → human review → stale detection, grounded AI with citations, provenance hashing, the design system, CI and the screenshot tooling) and drops the career-specific parts. `CLAUDE.md` holds the operating rules; this file is the source of truth for *what* to build.

---

## 1. Why this, and not the old idea

### Assessment of The Continental v0.3.0
What I checked: a fresh clone at `17171fc` (about 36k lines including docs), the README, vision, changelog, data models, `evidence_match.py`, `dossier_extraction.py`, `evidence_reviews.py`, the screenshots and CI.

**Good cop: what's worth keeping**
- **Requirement → evidence → human review**, with every candidate linking back to an inspectable record.
- **Provenance:** original sources stored with a SHA-256 fingerprint; AI extraction rejected unless every value cites an exact excerpt; owner approval required per suggestion.
- **Stale detection:** `EvidenceReview.snapshot_fingerprint` marks a human decision stale when the underlying record changes. This is the single most valuable piece, and it is exactly what compliance attestations need.
- Consent-gated AI provider, Alembic migrations, CI, 237 tests, a dry-run-first demo seeder, identity-verified screenshot capture.
- A distinctive dark/gold design system and a polished two-pane Dossier workspace.

**Bad cop: why nobody would use it as is**
1. It's a job tracker with résumé matching. Teal and Huntr already do this, polished, with free tiers.
2. Job seekers use these tools for a few months and leave.
3. Setup needs Docker + Postgres + Python + Node, with Windows-only commands, to track jobs.
4. Matching on literal skill tags is weaker than pasting a posting into any chat model.
5. It's a full-stack CRUD app in a portfolio that's otherwise security work. It doesn't show security skill.
6. The UI hedges constantly ("does not establish proficiency", "no qualification is inferred").

### The gap Adjudicator fills
- **Maester** (MIT, PowerShell/Pester) runs 200+ Microsoft 365 / Entra security tests and outputs JSON with `TenantId`, `ExecutedAt` and `Tests[]` (`ID`, `Title`, `Result`, `Severity`, `Tag`, `Block`, `ResultDetail`, `HelpUrl`).
- **ScubaGear** (CISA, CC0) checks a tenant against the SCuBA baselines and outputs `ScubaResults_<uuid>.json` (UTF-8 **with BOM**) with `MetaData`, `Summary`, `Results.{AAD,EXO,SharePoint,Teams,…}[].Controls[]` (`Control ID`, `Requirement`, `Result`, `Criticality`, `Details`). Version 2.0 added a before/after diff between two runs.
- Both answer "is it right now?". Neither keeps a tamper-evident history across tools, maps results to the frameworks an auditor asks about, records who signed off and when that sign-off went stale, or exports a verifiable evidence pack for an audit period.

### The gap Excommunicado fills
- Auditors routinely ask for periodic user access reviews (SOC 2 CC6, ISO 27001 A.5.18, NIST CSF PR.AA-05).
- Entra has built-in access reviews, but they need Entra ID P2 or ID Governance licences. Many small businesses run Microsoft 365 Business Premium, which includes P1 only, so they review access in spreadsheets with no record of who decided what.
- Excommunicado reads the access itself through Microsoft Graph (read-only), runs the review, generates the clean-up, verifies it happened, and feeds the result into Adjudicator as audit evidence.
- It reuses the Continental's strongest piece directly: a reviewed decision goes **stale** when the thing reviewed changes, and new access granted after a review shows as **unreviewed**.

**Not competing with:** Maester or ScubaGear (we consume their output), or full GRC platforms like Comp AI, CISO Assistant or Vanta (no policy management, vendor risk, HR integrations or multi-tenant SaaS).

**Honest risks**
- Demand is unproven. Likely users are MSPs and IT leads at small and mid-size orgs facing audits or cyber-insurance forms. We validate by dogfooding on the lab tenant and sharing with the Maester community after v1.0.
- Maester has hinted at a future trend report, and ScubaGear already diffs two runs. Our moat is the combination: multi-tool timeline + control mapping + attestations with staleness + hash chain + period evidence packs + access reviews for tenants without P2.
- Daniel's lab tenant is Entra ID Free with no M365 licences, so many Maester and ScubaGear checks will be skipped. The product must be fully demonstrable on fixtures.
- Excommunicado works well on the free lab tenant (users, guests, roles, groups and apps are readable, and fake ones are free to create), but sign-in activity and PIM data need premium licences. It must show those as **unknown**, never guess.
- Remediation changes a real tenant. It's script-generation by default, direct execution is opt-in, and hard guardrails are enforced in code (Phase 11).

---

## 2. Feature candidates: good cop / bad cop

| Feature | Good cop | Bad cop | Verdict |
|---|---|---|---|
| Import ScubaGear + Maester JSON | No reinventing 300+ checks; credible in the M365 community | Upstream schemas change | ✅ Build, with versioned parsers and contract tests on fixtures |
| Append-only, hash-chained, signed evidence ledger | Tamper evidence is the core value; strong security talking point | Key management | ✅ Build. Ed25519 key generated locally; public key in every export |
| Control catalogs + mappings (check → control) | What auditors actually ask for | CIS, SOC 2 and ISO texts are copyrighted | ✅ Build. Ship NIST CSF 2.0 and CISA SCuBA texts (public domain / CC0); CIS, SOC 2 and ISO as **IDs only**, with "bring your own licensed text" import |
| AI-suggested mappings with citations | Reuses the Continental's grounded extraction + approval | AI mappings can be wrong | ✅ Build. Suggestions only; nothing applies without owner approval |
| Attestations with staleness | Reuses `EvidenceReview` fingerprinting; unique selling point | — | ✅ Build |
| Exceptions / risk acceptance with expiry | Real audit workflow; small | — | ✅ Build (small) |
| Period coverage ("held for 87 of 90 days") and drift timeline | The answer to "was it enforced all year?" | Gaps between runs are unknowable | ✅ Build. Gaps are shown as **unknown**, never assumed passing |
| Verifiable evidence pack (zip + manifest + signature + offline verifier) | The thing you hand an auditor | — | ✅ Build |
| Scheduled collection (PowerShell collector, GitHub Actions example, ingest tokens) | Makes it continuous | Credentials handling | ✅ Build. Scoped ingest-only tokens; the collector never stores tenant credentials |
| **Excommunicado: identity snapshots from Graph** (users, guests, roles, groups, app permissions) | Real Microsoft Graph and IAM work, not just importing others' output | Permissions, throttling, licence-dependent data | ✅ Build in v1.1. Read-only, certificate auth, least privilege, licence-aware |
| **Excommunicado: review campaigns** with recommendations and staleness | Fills a licensing gap; reuses the review engine; auditors ask for it | Single-owner app, so reviewers can't log in | ✅ Build. Offline XLSX round-trip for reviewers, HMAC-checked on import |
| **Excommunicado: remediation** | Closes the loop: "revoke" actually happens and is verified | Writing to a tenant can lock people out | ✅ Build, script-generation by default; direct execution opt-in with hard guardrails |
| Reviewer portal with its own logins | Nicer for managers | Internet-facing, multi-user auth | ❌ Not now. XLSX round-trip instead |
| Security questionnaire answering, cited from the ledger | Real pain; differentiator | Hallucination risk; AI questionnaire tools are getting common | ✅ Build in v1.3. Every answer must cite ledger entries or it's rejected; "Unknown" when no evidence |
| Read-only MCP server | Pairs with Gatehouse; AI-role keyword | — | ✅ Build (small) |
| Teams / generic webhook alerts on drift | Cheap, useful | — | ✅ Build (small) |
| Microsoft Sentinel output | Matches the SC-200 track | Needs Azure workspace | ⏸ Later, after v1.3, when Daniel sets it up |
| Our own Graph-native **posture checks** | More control | Duplicates Maester | ❌ No. Contribute tests upstream to Maester instead (Excommunicado reads identity inventory, not configuration checks) |
| Policy authoring, vendor risk, HR, multi-tenant SaaS, RBAC/SSO | "Enterprise" | Huge, and a weaker copy of Comp AI / CISO Assistant | ❌ No |
| Compliance percentage score | Looks nice | Fake precision | ❌ No. Keep the Continental principle: named statuses with reasons |
| Keep the career modules | Sunk cost | Dilutes the story | ❌ No. Archived in git history and the `v0.3.0` tag |

---

## 3. Name and positioning

- **Name: Adjudicator.** In John Wick, the Adjudicator is the High Table's auditor, sent to check who followed the rules. Same subtle-theme approach as the Continental: the reference is there for people who get it; everyone else sees a serious product name. CLI: `adjudicator`, short alias `adj`.
  - Considered "Marker": rejected because it collides with a very popular open-source PDF-to-Markdown project of the same name.
  - The name lives in one constant (`apps/api/adjudicator/branding.py` + `apps/web/src/lib/branding.ts`), so changing it later is one PR. Record the decision in ADR 0001.
- **Excommunicado** is the access-review module inside Adjudicator, not a separate product. In John Wick, being excommunicado means the High Table cuts off all your access, which is what this module decides. Shown in the sidebar as "Excommunicado · Access reviews"; CLI commands live under `adj access …` (`adj collect identity` for snapshots).
- Future modules can follow the same pattern (a themed name plus a plain label).
- **Tagline:** "Tamper-evident security evidence for Microsoft 365." Excommunicado's: "Access reviews for every Entra tenant, not just the ones with P2."
- **Repo:** Daniel renames `the-continental` → `adjudicator` on GitHub (Settings → Rename). GitHub redirects the old URL, and history and the v0.1–v0.3 releases stay as the project's origin story.
- **Theme stays subtle:** keep the dark/gold design system and serif display type. Product language: **Ledger** (evidence history), **Docket** (a control and its evidence), **Ruling** (an attestation), **Writ** (exported evidence pack), **Campaign** (an access review), **Excommunication** (an approved revocation). Every themed term must have a plain-English label next to it in the UI.

---

## 4. Domain model

Replace the career schema with a **new Alembic baseline**. Don't migrate career data: it was local-only. Use a **new compose project and volume name** (`adjudicator_pg`) so Daniel's old `continental_postgres_data` volume is never touched.

| Entity | Key fields | Reuses |
|---|---|---|
| `Tenant` | id, display_name, tenant_guid, primary_domain, is_demo | `Profile` (singleton → many) |
| `Artifact` | sha256 (PK), media_type, size, storage_path, created_at | Source fingerprinting |
| `CollectionRun` | id, tenant_id, tool (`scubagear`\|`maester`\|`manual`), tool_version, executed_at, imported_at, artifact_sha256, parser_version | `Opportunity` (saved source) |
| `Check` | check_ref (`scuba:MS.AAD.1.1v1`, `maester:MT.1001`), tool, title, help_url | `Skill` |
| `CheckResult` | run_id, check_ref, outcome (`pass`\|`fail`\|`warn`\|`manual`\|`skipped`\|`error`\|`not_applicable`), severity, details_redacted | `Evidence` |
| `EvidenceItem` | id, tenant_id, kind (`check_result`\|`document`\|`screenshot`\|`note`), artifact_sha256, collected_at, title | `Evidence` |
| `Framework` | key, name, version, licence, text_included | — |
| `Control` | framework_id, ref, title, text (nullable when licensed), family | `Requirement` |
| `Mapping` | check_ref, control_id, origin (`curated`\|`ai_suggested`\|`owner`), status (`pending`\|`approved`\|`rejected`), rationale, citation_excerpt | `OpportunityAttribution` + extraction approval |
| `Ruling` (attestation) | control_id, tenant_id, decision (`effective`\|`ineffective`\|`not_applicable`), note, evidence_fingerprint, freshness_days, created_at | `EvidenceReview` (stale fingerprint) |
| `Exception` | control_id, tenant_id, justification, owner_name, expires_at | — |
| `LedgerEntry` | seq, tenant_id, entry_type, payload_sha256, prev_hash, entry_hash, signature, created_at | — |

### Excommunicado entities (Phase 9 onwards)

| Entity | Key fields | Reuses |
|---|---|---|
| `IdentitySnapshot` | id, tenant_id, taken_at, completeness (`complete`\|`partial`), missing_scopes, artifact_sha256 | `CollectionRun` |
| `Principal` | object_id, kind (`member`\|`guest`\|`service_principal`\|`group`), display_name_redacted, enabled, created_at, last_sign_in (nullable; `unknown_reason` when unavailable) | — |
| `Resource` | object_id, kind (`directory_role`\|`group`\|`app_role`\|`oauth_scope`), display_name, privileged (bool) | — |
| `AccessGrant` | snapshot_id, principal_id, resource_id, assignment_type (`active`\|`eligible`\|`member`\|`owner`\|`app_permission`\|`delegated_grant`), grant_fingerprint | `Evidence` |
| `ReviewCampaign` | id, tenant_id, scope, snapshot_id, due_at, status (`open`\|`completed`\|`overdue`), hmac_key_ref | `Opportunity` |
| `ReviewItem` | campaign_id, grant_fingerprint, reviewer_label, recommendation_codes, decision (`keep`\|`revoke`\|`needs_info`\|null), justification, decided_at, review_status (`current`\|`stale`) | `EvidenceReview` |
| `Remediation` | review_item_id, mode (`script`\|`direct`), state (`planned`\|`executed`\|`verified`\|`not_observed`\|`failed`), verified_by_snapshot_id | — |

All of these write to the ledger. A grant's `grant_fingerprint` is the sha256 of (principal, resource, assignment type, scope), which makes "unreviewed since the last campaign" and "changed since it was reviewed" deterministic.

### Control status (deterministic, documented in `docs/statuses.md`)
For a tenant, control and point in time, using only approved mappings:
- **Excepted:** an unexpired Exception exists.
- **Failing:** any mapped check's latest result is `fail`.
- **Partial:** no `fail`, but at least one `warn`/`manual`/`error`, or some mapped checks have no result.
- **Satisfied:** every mapped check's latest result is `pass` or `not_applicable`.
- **No evidence:** no mapped check has any result, and no manual evidence exists.
- **Stale:** overlays any of the above when the latest result is older than the control's freshness window (default 7 days).

A **Ruling** is shown separately: `current`, or `stale` (evidence fingerprint changed, or older than `freshness_days`, default 90). No percentages anywhere except measured period coverage (§5, Phase 8).

---

## 5. Releases and phases

Each phase is one branch and one PR. Each release is a tag. Phases 0–7 must be fully demonstrable with fixtures, no Microsoft tenant needed.

### v1.0 "Ledger"

#### Phase 0: Reset and rebrand
- Tag the current `main` as `continental-final` (the `v0.3.0` release stays).
- Move the Continental product docs to `docs/archive/continental/` (vision, design references, development slices, releases). Keep `design-system.md` and `design-principles.md`, rewritten for Adjudicator.
- Delete the career modules: Profile, Experience, Projects, Certifications, Skills, Dossier/opportunities. Keep the reusable patterns as generic modules (`provenance.py`, `grounded_extraction.py`, `reviews.py`), plus the app shell, navigation and design tokens.
- Rename the Python package `app` → `adjudicator`, add `branding.py` / `branding.ts`, and update package metadata.
- **One-command start:** `docker compose up` builds and runs `db`, `api` and `web`, all bound to `127.0.0.1`, and seeds the demo when `ADJ_DEMO=1`. Keep the manual three-terminal setup as a fallback in `docs/development.md`, with both PowerShell and bash commands.
- Add `scripts/check.ps1` and `scripts/check.sh` (the local check from `CLAUDE.md`).
- CI: ruff, mypy (new code), pytest, bandit, pip-audit, ESLint, all frontend tests in one `npm test`, `next build`, `npm audit --omit=dev`, CodeQL.
- Copy pass: delete the hedging boilerplate. One sentence per screen where a caveat is genuinely needed; the full rules live in `docs/statuses.md`.
- ADRs: 0001 name, 0002 reuse vs rewrite, 0003 new DB baseline.
- **AC:** fresh clone → `docker compose up` → the app loads at `http://127.0.0.1:3000` with an empty-state Overview; CI green; no references to the Continental outside `docs/archive/` and the README "Origins" section (`git grep -i continental` check in CI, with an allowlist).

#### Phase 1: Domain model and fixtures
- Implement §4 models, the new Alembic baseline and Pydantic schemas.
- **Fixtures** (hand-written or generated, fictional): tenant "Harbourline Dental Group (fictional)", `harbourline.example`. A generator script (`scripts/fixtures/generate.py`, seeded and deterministic) writes **90 days** of runs: daily Maester and weekly ScubaGear, with a scripted story:
  - day 31: the "Require MFA for all users" Conditional Access policy is disabled → 3 days failing → restored;
  - day 52: legacy authentication allowed for one break-glass group → added as an Exception with 30-day expiry;
  - day 60–64: no runs (collector outage), which must show as **unknown**, not pass;
  - day 75: a new admin role assignment flips a privileged-access check to `warn`.
- Field shapes must match the real tools (§1). ScubaGear is CC0, so a trimmed copy of its sample report may be vendored for parser contract tests, with the licence noted in `fixtures/README.md` and the tenant identifiers replaced. Maester fixtures are written by hand from its documented fields. No real tenant data anywhere.
- **AC:** the generator is deterministic (same seed → byte-identical files); model tests; migration up/down test on Postgres and SQLite.

#### Phase 2: Importers
- `adj import scubagear PATH` and `adj import maester PATH`, plus `POST /api/runs` (multipart upload) and an upload screen.
- Parsers are versioned (`parser_version`). ScubaGear: decode with `utf-8-sig`; strip HTML from `Requirement` (it embeds `<div class='policy-indicators'>…`) with a safe parser, never a regex on untrusted HTML; map `Result` (`Pass`, `Fail`, `Warning`, `N/A`, error values) to the `outcome` enum. When ScubaGear marks a result as omitted or incorrect (`OmittedEvaluationResult`, `IncorrectResult`, `OriginalResult`), keep both the original and the adjusted result and show the owner's override. Maester: map `Passed`/`Failed`/`Skipped`/`NotRun`/`Error`/`Investigate`/`Info` (`Investigate` → `manual`, `Info` → `not_applicable`; record the choice in an ADR) and keep `Tag`/`Block`.
- Store the raw file as a content-addressed `Artifact`; importing the same file twice is idempotent (same sha256 → same run, clear message).
- **Redaction:** `details_redacted` replaces UPNs, emails, object IDs and IPs with stable salted tokens (`user-7f3a…`). The salt is per tenant and stored locally. The raw artifact is kept but never rendered in the UI or exported unless the owner opts in per export.
- Limits: 50 MB per upload, JSON depth limit, a refusal when a file doesn't look like the claimed tool's output, and clear errors.
- **AC:** contract tests for each fixture version; Hypothesis fuzzing of both parsers (no crash, no unhandled exception); redaction tests prove no UPN or email from fixtures appears in any API response.

#### Phase 3: Evidence ledger
- Every import, uploaded document, Mapping approval, Ruling and Exception appends a `LedgerEntry`: `entry_hash = sha256(prev_hash || canonical_json(payload))`, signed with an Ed25519 key generated on first start (`data/keys/`, permissions 0600, never committed, never in logs).
- Append-only: Postgres trigger blocking `UPDATE`/`DELETE` on `ledger_entries`; application guard plus a test for SQLite.
- `adj ledger verify` re-walks the chain and checks every signature and artifact hash; reports the first broken link precisely.
- Ledger screen: a filterable chronological list with entry type, actor, linked objects and a "verified" indicator.
- **AC:** tests tamper with a payload, a hash, a signature, a deleted row and a reordered row, and each is detected with the right message; key file permission test; verify runs over 10k entries in under 5 s.

#### Phase 4: Frameworks and mappings
- Ship catalogs as YAML under `catalogs/`:
  - **CISA SCuBA baselines** (CC0): full text; each ScubaGear check maps to its own control automatically.
  - **NIST CSF 2.0** (public domain): full text.
  - **CIS Microsoft 365 Foundations, SOC 2 TSC, ISO/IEC 27001:2022 Annex A:** IDs and short neutral titles only, `text_included: false`. `adj catalog import-text` lets an owner attach their own licensed text locally (never committed, never exported unless the owner opts in).
- **Curated mappings** (`catalogs/mappings/*.yaml`): Maester and ScubaGear checks → NIST CSF 2.0 subcategories, each with a one-line rationale. Mark them `origin: curated`; aim for coverage of every check present in the fixtures, not completeness.
- **AI-suggested mappings:** port the Continental's grounded-extraction flow. Given a check (title + description) and a control set, the model proposes mappings with a rationale and an exact excerpt from the control text. Validation rejects any excerpt not found verbatim. Results land as `pending`; the owner approves or rejects each one in the UI. The provider is disabled by default, requires explicit consent per request, and has a deterministic fake provider for tests. Support Anthropic and OpenAI behind one interface; the model name comes from config.
- **AC:** catalog schema validation in CI; licence field required; a test that fails if any `text_included: false` catalog contains text longer than its title; the AI flow is tested offline with the fake provider (valid, invalid excerpt, refusal, timeout).

#### Phase 5: Dockets, rulings and exceptions
- **Docket view** (port of the Evidence Match workspace): left pane is a control navigator with status filters (Failing, Partial, Stale, No evidence, Excepted, Satisfied); right pane shows the selected control's text, mapped checks with latest results, the run history, manual evidence and the current Ruling.
- **Rulings:** port `EvidenceReview`. The `evidence_fingerprint` is the sha256 of the sorted set of (check_ref, latest result id, outcome) + manual evidence hashes at ruling time. A ruling becomes **stale** when that fingerprint changes or it passes `freshness_days`, and the UI says exactly why ("MS.AAD.3.1v1 changed from pass to fail on 2026-…").
- **Exceptions:** create with justification, owner name and expiry (max 365 days). Expired exceptions drop off automatically and show in an "Expired" list.
- Manual evidence: upload a PDF/PNG (policy document, screenshot) to a control; stored as an Artifact and ledgered.
- **AC:** status computation property tests (every combination in §4 has an expected status); staleness tests for both triggers; Playwright e2e: open a failing control, add an exception, see the status change, see the ledger entry.

#### Phase 6: Overview and design pass
- Overview: tenant posture at a glance (count of controls per status per framework), latest runs and their age, recent drift events, stale rulings and expiring exceptions. No score.
- Runs screen: list, detail, and a diff between any two runs of the same tool (new fail, new pass, new check, removed check).
- Apply the design system consistently; check desktop and mobile; keyboard navigation and visible focus; WCAG AA contrast on the gold accent.
- **AC:** the screenshot capture scripts (ported from `scripts/v03/`) produce identity-verified captures of every screen from the demo seed; axe-core checks pass with no serious violations.

#### Phase 7: Writ (evidence pack)
- `adj export writ --tenant T --framework nist-csf-2 --from 2026-09-01 --to 2026-11-30` and a UI button produce a zip:
  - `manifest.json`: every file with sha256, the ledger range, the public key and the signature over the manifest;
  - `summary.html`: a self-contained report (no external requests) with each control's status over the period, rulings, exceptions and gaps;
  - `controls/<ref>/`: redacted check results and attached manual evidence;
  - `verify.py`: a standalone stdlib + `cryptography` verifier, also runnable as `adj verify writ.zip`.
- Redacted by default; raw artifacts are included only with `--include-raw` and an on-screen warning.
- **AC:** round-trip test (export → verify passes); tamper tests (edit any file → verify fails naming the file); the summary HTML passes the screenshot and a11y checks; a sample writ from the demo is published in `docs/sample-writ/`.

**Release v1.0.0.** README rewritten (§7), demo GIF, release notes.

### v1.1 "Excommunicado" (access reviews)

> Every quarter, auditors ask the same thing: "Show me someone checked who has access, and removed what shouldn't be there." Entra's built-in access reviews need Entra ID P2 or ID Governance licences that many small businesses on Business Premium (P1) don't have, so they do it in spreadsheets. Excommunicado does it from Microsoft Graph, records every decision in the ledger, and flags new access granted since the last review.

All of v1.1 must be demonstrable on fixtures. Graph is mocked in tests with recorded **fictional** responses.

#### Phase 8: Timeline and period coverage
- Per control: a timeline strip of daily status over the selected period, with **unknown** for days without a run.
- Period coverage: "Satisfied on 84 of 90 days · Failing 3 · Unknown 3", computed from runs, never interpolated.
- Drift events: a list of transitions (pass → fail, fail → pass, new warn) with links to the two runs.
- The writ gains a coverage table.
- **AC:** coverage tests on the fixture story (Phase 1) produce the exact expected numbers; no day without a run is ever counted as satisfied.

#### Phase 9: Identity snapshots from Microsoft Graph
- New collector `tool = graph_identity`. `adj collect identity --tenant T` signs in with an **app registration using certificate auth** (MSAL, no client secrets) or, for interactive use, device-code sign-in with the owner's own account.
- **Read-only permissions only.** Verify the least-privilege set against the current Microsoft Graph permissions reference and document it in `docs/graph-permissions.md` with the reason for each. Expected: users and guests, directory role assignments (including PIM eligible/active where the licence allows), group memberships and owners, service principals with app-role assignments and delegated OAuth grants, and credential expiry dates on app registrations.
- One snapshot = one JSON artifact (hashed, ledgered) normalised into `Principal`, `Resource`, `AccessGrant` (§4). Graph paging, throttling (respect `Retry-After`) and partial failures are handled; a snapshot that didn't complete is marked `partial` and says what's missing.
- **Licence-aware:** sign-in activity needs a premium licence. When unavailable, last sign-in is shown as **unknown** with the reason, never "never signed in". The same goes for PIM data on Entra ID Free.
- Snapshot diff: grants added and removed between any two snapshots (the identity equivalent of the Runs diff).
- **Fixtures:** extend the Harbourline story with identity data: about 60 users, 20 guests (some stale, one from a domain that no longer matches any active partner), 6 Global Admins (one a disabled account, one a break-glass account), 25 groups, 12 enterprise apps (two with high-privilege Graph app permissions, one with no owner, one with a client secret expiring in 9 days). Snapshots on days 1, 45 and 88, with a new Global Admin added on day 70.
- **AC:** collector tests against recorded fictional responses with `respx` (paging, throttling, 403 on a missing permission → clear error naming the permission); normalisation tests; diff tests; redaction of UPNs, display names and object IDs in everything that leaves the API.

#### Phase 10: Review campaigns
- **Campaigns:** the owner creates a review with a scope (privileged roles, guests, a set of groups, app permissions, or all), a reviewer name per item group (for example "IT lead" for roles, "app owner" for apps), and a due date. Items are frozen from the latest snapshot.
- **Decisions per item:** `keep`, `revoke` or `needs_info`, with a required justification for `keep` on privileged items and for every `revoke`. Bulk decisions are allowed but each item still gets its own ledger entry.
- **Recommendations** (deterministic rules, documented in `docs/review-rules.md`, no AI needed): disabled account still holding a role; guest with no sign-in for 90+ days (only when sign-in data exists); Global Admin count above a threshold; standing admin where PIM-eligible is possible; app with high-privilege permissions and no owner; secret or certificate expiring within 30 days; guest from an unrecognised domain. Each recommendation explains itself in one sentence.
- **Offline reviewers:** export a reviewer's items to XLSX/CSV, so a manager who will never log in can fill in decisions, then import it back. The import is matched by item ID and a per-campaign HMAC, so edited or foreign rows are rejected with a clear message.
- **Staleness, ported from the Continental:** an access grant that appears *after* a campaign is **unreviewed**; a reviewed grant whose underlying assignment changed is **stale**. The Overview shows "4 privileged grants unreviewed since the Nov 15 review".
- **Mapping to controls:** a completed campaign is evidence for NIST CSF 2.0 PR.AA-05 (access permissions managed and reviewed) and, as IDs only, SOC 2 CC6.2/CC6.3 and ISO/IEC 27001:2022 A.5.15/A.5.18. It appears in dockets and writs like any other evidence.
- UI: a campaign list, a review workspace (port of the Docket two-pane layout: items left, principal details and recommendation right, keyboard shortcuts K/R/N for keep, revoke, needs info) and a completion summary.
- **AC:** rule tests for every recommendation against the fixture story; XLSX round-trip test, including a tampered-row rejection; staleness tests (the day-70 Global Admin shows as unreviewed after the day-45 campaign); Playwright e2e of a full campaign from creation to completion.

#### Phase 11: Remediation ("excommunication")
- **Default: generate, don't execute.** For each `revoke` decision, Excommunicado produces a reviewed remediation plan: a PowerShell script using the Microsoft Graph PowerShell SDK, one clearly commented block per item, with `-WhatIf` support. The owner runs it themselves.
- **Optional direct execution** (off by default, feature flag `ADJ_ENABLE_REMEDIATION=1`): uses a **separate** app registration with the minimal write permissions, documented in `docs/graph-permissions.md`. Requires a dry run first, then a typed confirmation of the tenant's primary domain, per campaign.
- **Guardrails, enforced in code with tests:**
  - never remove the last remaining Global Admin;
  - never touch accounts on the tenant's configured break-glass list;
  - never act on the signed-in operator's own account;
  - never delete users: remove the role or membership, or disable a guest; deleting is out of scope;
  - stop the whole batch on the first unexpected error and report exactly what was and wasn't done.
- **Verification:** the next identity snapshot confirms each revocation. The item moves from `revoked (pending verification)` to `revoked (verified)`, or flags `revocation not observed` if the access is still there. Everything is ledgered.
- **AC:** guardrail tests (each rule blocks the action with a specific message); script-generation golden tests; direct-execution tests only against mocked Graph; a verification test using the day-88 snapshot.

#### Phase 12: Continuous collection and alerts
- `collectors/Invoke-AdjudicatorCollection.ps1`: runs `Invoke-Maester` and/or `Invoke-SCuBA` with the owner's existing auth, then uploads the JSON with an ingest token. Works in Windows PowerShell 5.1 and PowerShell 7. Documented as a Windows Scheduled Task. Identity snapshots are scheduled the same way through `adj collect identity`.
- `examples/github-actions/collect.yml`: runs Maester in GitHub Actions with workload identity federation (no client secrets) and posts to a reachable Adjudicator instance. Clearly marked as an example.
- Ingest tokens: created in the UI, shown once, stored hashed (argon2), scoped to `runs:write` for one tenant, revocable, ledgered.
- Owner login: a local single-owner account (argon2 password hash, secure session cookie, CSRF protection) once the API is reachable by collectors. The default stays loopback-only.
- Alerts: generic webhook and Microsoft Teams incoming webhook on drift events, stale rulings, **new privileged grants since the last review**, overdue campaigns and expiring app credentials, with a dry-run "send test" button. Payloads contain redacted data only.
- **AC:** collector Pester tests with mocked `Invoke-Maester`/`Invoke-SCuBA`; token scope tests (an ingest token can't read anything); webhook tests against a local mock server; auth tests (CSRF, session fixation, rate-limited login).

**Release v1.1.0.** Release notes lead with Excommunicado; demo GIF of a campaign, from new Global Admin alert to verified revocation.

> **Superseded (2026-12-12):** Phases 13–16 below are folded into the roadmap. Phase 13 (MCP) and Phase 16 (questionnaires) move to v7 "Charon"; Phase 14 (lab tenant) moves to v9 "Field Test"; Phase 15 (launch polish) was largely delivered in Phase 12B, and the rest moves to v10. See `docs/roadmap/ROADMAP.md`.

### v1.2 "Live"

#### Phase 13: Read-only MCP server
- `adj mcp` (stdio) using the official Python MCP SDK. Tools: `list_frameworks`, `control_status`, `control_history`, `drift_events`, `access_review_status`, `unreviewed_privileged_grants`, `get_ledger_entry`, `verify_ledger`. No write tools, and no remediation through MCP ever. Redacted data only.
- Document using it from Claude Desktop/Code, and note it works behind Gatehouse.
- **AC:** MCP protocol tests with the SDK's test client; a test proving no tool can mutate state.

#### Phase 14: Live lab tenant (needs Daniel)
- Claude Code writes `lab/Seed-ExcommunicadoLab.ps1`. **Daniel runs it** in his lab tenant: it creates clearly fake users and guests (prefix `lab-`), a few groups and role assignments (including a disabled admin), and one app registration with a short-lived secret, so there's real identity data to review. It also writes a teardown script that removes only `lab-` objects.
- Daniel creates the read-only app registration (certificate auth) and grants admin consent, following `docs/graph-permissions.md` step by step.
- Run identity snapshots, a full campaign and a script-only remediation against the lab. Run Maester and ScubaGear too; expect many skipped posture checks on Entra ID Free, shown honestly as `skipped`.
- Optional, Daniel's decision: an Entra ID P2 trial for sign-in activity and PIM data. Check cost and card requirements first. **Stop and ask** before anything that might cost money.
- Capture real (redacted) screenshots alongside the fictional ones, clearly labelled.
- **AC:** a real snapshot, campaign and verified revocation in the lab; redaction checked by eye on every screen before publishing; notes in `docs/progress.md`.

#### Phase 15: Launch polish
- `docs/` site (mkdocs-material on GitHub Pages): getting started, statuses, ledger and verification, catalogs and licensing, collectors, Graph permissions, review rules, remediation guardrails, threat model, FAQ ("why not just Maester?", "why not Entra access reviews?").
- `SECURITY.md`, `docs/threat-model.md` (STRIDE over upload, ledger, keys, tokens, Graph credentials, remediation, webhooks, AI provider, MCP).
- README benchmark numbers: import and snapshot performance, ledger verification time.
- **AC:** docs build with zero warnings in strict mode; every README claim has a test, doc page or eval behind it.

**Release v1.2.0.**

### v1.3 "Answer"

#### Phase 16: Questionnaire answering
- Import a security questionnaire (CSV or XLSX; owner picks the question column). Parse XLSX safely (openpyxl with defusedxml installed; size and row caps).
- For each question, the model drafts: answer (`Yes`\|`No`\|`Partial`\|`Unknown`), a short explanation, and **citations** to ledger entries, controls and access-review campaigns. The prompt contains only redacted ledger data for the selected tenant.
- Validation rejects any answer whose citations don't exist or don't belong to the tenant, and any `Yes`/`Partial` with no citation. When nothing relevant exists, the answer must be `Unknown`.
- Review screen: approve, edit or reject each answer; edits are ledgered. Export the questionnaire back to XLSX/CSV with answers and an evidence-reference column.
- Ship two **fictional** sample questionnaires (about 30 generic questions each, written from scratch, not copied from SIG/CAIQ or any vendor's form).
- **Eval harness:** `evals/questionnaire/` with expected answers for the demo tenant; report citation validity and answer accuracy for the fake provider (CI) and, when an API key is present, the real provider (manual run, results in `docs/evals.md` with the date and model).
- **AC:** offline tests for every validation rule; e2e with the fake provider; the eval runs and writes a report.

**Release v1.3.0.** Microsoft Sentinel output is the next plan, once Daniel has a workspace.

---

## 6. Reuse map (what moves where)

| From the Continental | To Adjudicator |
|---|---|
| `evidence_match.py` + `evidence-match-workspace.tsx` | Docket view (control ↔ mapped checks/evidence) and the Excommunicado review workspace (items ↔ principal details) |
| `evidence_reviews.py` + `evidence-review-controls.tsx` (fingerprint, stale) | Rulings, and Excommunicado review decisions (unreviewed / stale grants) |
| `dossier_extraction.py` (consent, grounded excerpts, validation) | AI mapping suggestions (Phase 4) and questionnaire answers (Phase 16) |
| `dossier_approval.py` + `approval-review.tsx` | Approving AI-suggested mappings and answers |
| `dossier_provenance.py` / `source-provenance.tsx` (SHA-256 source checks) | Artifact store and ledger |
| `opportunities.py` (save original source) | Collection runs storing raw artifacts |
| Shell, sidebar, context bar, design tokens, fonts | Kept |
| `scripts/demo/seed_v03_demo.py` (dry-run-first seeder) | Demo seeder for the fixture story |
| `scripts/v03/` screenshot capture + readiness checks | Kept and retargeted |
| Profile, Experience, Projects, Certifications, Skills pages | Deleted (in git history) |

---

## 7. README shape (v1.0, extended at v1.1)
1. One-line pitch + hero screenshot of a Docket showing the day-31 MFA drift with a stale ruling.
2. "Why not just Maester / ScubaGear?" in four bullets (we run on top of them).
3. 60-second quick start: `docker compose up` with `ADJ_DEMO=1`.
4. What works: ledger, dockets, rulings, writs (with a sample writ link). From v1.1: an Excommunicado section with a screenshot of a review campaign and the "unreviewed since last review" alert.
5. Framework licensing note (what ships with text and what's IDs-only).
6. Security model in five lines and a link to the threat model.
7. Origins: "Started as The Continental, a career evidence tracker (v0.1–v0.3)."

---

## 8. Global definition of done
- The phase's acceptance criteria pass, and the local check passes on Windows (`scripts/check.ps1`) and in CI (Linux).
- New behaviour has tests; unit tests make no network calls.
- No real tenant data, credentials, keys or tokens in the repo, fixtures, screenshots, logs or exports.
- Every screen works on the demo seed with a fresh clone and `docker compose up`.
- Nothing writes to a Microsoft tenant except Excommunicado remediation, behind its feature flag and guardrails (Phase 11).
- `docs/progress.md` is updated; user-visible changes are in `CHANGELOG.md`.
