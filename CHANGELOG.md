# Changelog

## v5.0.0 — "Rules of the Table" (released 2026-12-17)

### v5 M0: Plan and custom checks as data
- `docs/roadmap/v5-plan.md`: where v4 is weak, a competition re-check, the Graph facts behind three new read permissions, milestones and bars.
- **Custom checks:** your own rules in TOML over the latest identity snapshot, with a fixed set of operators and no code, each with passing and failing cases. `adj checks list|test|run`; results are imported as a run (tool "Custom checks"), map to controls and travel in writs. Unknown data is never counted as passing. Three built-in Entra checks (ADR 0034, `docs/checks.md`).

### v5 M1: Conditional Access snapshots and diffs
- **Conditional Access screen:** every policy in plain English, as it stood on each snapshot, and every change between them ("Require MFA for all users: On → Off"). `adj collect ca` (read-only, `Policy.Read.All`), `adj ca import|show`; snapshots are stored redacted and ledgered (ADR 0035, `docs/conditional-access.md`).
- Custom checks can target Conditional Access policies; two built-in: an enforced legacy-authentication block and an enforced MFA policy for all users.
- Writs carry `configuration/conditional-access.json` and list the period's changes.
- The demo shows its 1 October story as configuration: the MFA policy off for three days.
- **Fixed (from M0):** built-in custom checks no longer turn a tenant's controls Partial before it has run `adj checks run`; custom checks are an optional source, like Prowler and TCM.

### v5 M2: Sign-in methods and Secure Score history
- **Sign-in methods screen:** which authentication methods are on and for whom, and every change ("SMS: on → off"). `adj collect auth-methods` (read-only, `Policy.Read.AuthenticationMethod`); snapshots are stored redacted and ledgered.
- **Secure Score kept beyond Microsoft's 90 days:** `adj collect secure-score` (read-only, `SecurityEvents.Read.All`) stores each day once and never changes it. Shown as Microsoft's own number, never as a percentage or a status.
- `adj posture import` for saved collections; writs carry `configuration/authentication-and-secure-score.json`.
- New built-in check CHK-AM-01: SMS and voice call switched off. Checks can target `auth_methods` (ADR 0036, `docs/posture.md`).

### v5 M3: Evidence as code (a reviewed policy repository)
- **Policy repository:** mappings, exceptions, freshness windows, custom checks and separation-of-duties rules as reviewed TOML files in Git. `adj policy export|plan|sync|drift` (ADR 0037, `docs/policy-repository.md`).
- Each sync is one transaction, ledgered with the commit and author it applied; a sync refuses uncommitted changes. Nothing is deleted: mappings are rejected, exceptions ended (new `exception.ended` ledger entry), rule files moved aside.
- **Drift:** changes made in the UI since the last sync are listed on the new **Policy repository** screen and by `adj policy drift --fail-on-drift`.
- Writs carry `configuration/policy-repository.json`: each sync in the period with its commits and changes, and the drift at export.
- The demo has the story: the repository started on 2 November, a reviewed pull request on 20 November (an exception renewed, a 90-day freshness window, the team's own check), and an exception added in the UI on 25 November showing as drift.

### v5 M4: Policy documents with review cadences
- **Policy documents:** policies and standards with an owner, a version and a review cadence, attached to the controls they support. States are named: Current, Due soon, Overdue (ADR 0038, `docs/documents.md`).
- A document past its review date makes the controls it supports **Stale**, with the reason. Each review is a ledgered ruling on the document.
- **Reminders** through the existing Teams and webhook channels: new alert kind "Policy documents due for review".
- New **Policy documents** screen, `adj documents list|review`, and `documents/policy-documents.json` in writs.
- The demo's information security policy is overdue since 30 October, so its controls show as Stale.

## v4.0.0 — "Blood Oath" (released 2026-12-13)

Excommunicado grows from access reviews into identity governance: who can become a Global Administrator and how, toxic combinations as rules with sources, apps rated as identities, a review queue ranked by risk with its accuracy measured, and evidence of how each review was done.

### v4 M0: Plan and a 2,000-identity test tenant
- `docs/roadmap/v4-plan.md`, and a deterministic fictional tenant (Pemberton Logistics, about 2,000 identities, 291 groups, 151 service principals, PIM) with its planted tier-0 routes and separation-of-duties cases written down.

### v4 M1: Workload identities
- **Workload identities screen:** every app and service principal with a named level (Critical to None) and the reasons: permissions as good as Global Administrator, high-impact permissions, no owner, third-party, secrets, long-lived or expiring credentials. Whether an app is used is shown as unknown, never guessed (ADR 0029, `docs/workloads.md`).
- Writs carry the assessment (`identity/workloads.json`). Snapshots now keep credential start dates and whether an app belongs to this tenant.

### v4 M2: Paths to tier 0
- **Paths to tier 0 screen:** everyone who holds Global Administrator, Privileged Role or Privileged Authentication Administrator, or a Graph permission as good as one, and everyone who can obtain one through nested groups, ownership of a role-assignable group, owning an app or controlling apps as an app admin, with the shortest route in plain English. JSON and CSV export (ADR 0030, `docs/tier0.md`).
- Access reviews flag grants on such a path (`tier0_path`).

### v4 M3: Separation-of-duties rules as data
- **Separation of duties screen:** people who hold both sides of a toxic combination, from rules written as TOML with sources and framework IDs. Built-in rules for assigning roles while controlling apps or running the reviews; add your own (payments, vendors) in the data folder. Nested groups and eligible roles count (ADR 0031, `docs/sod.md`).
- `adj sod test` checks each rule's expected matches against a fictional fixture; `adj sod list`.
- Access reviews flag both sides of a conflict (`sod_conflict`). Writs carry `identity/sod.json` and `identity/tier0.json`.

### v4 M4: Risk-ranked reviews
- **Every review item has a risk level** (High, Elevated, Routine) with the reasons and their points: tier-0 roles and paths, disabled or idle accounts, separation-of-duties conflicts, standing privileged access, guests, ownerless apps. The queue puts High first; reviewer sheets carry a Risk column. Not a probability, and unknown sign-in never counts (ADR 0032, `docs/risk.md`).
- Measured against fictional review labels for the Pemberton tenant: 98.8 % precision and 100 % recall on 6,611 items, published with what that does and doesn't show.

### v4 M5: Review-quality evidence
- **Review quality on every access review:** per reviewer, decisions, kept and revoked, bulk and sheet use, and pace, from the ledger. Named flags (kept everything, fast, mostly bulk, high-risk kept in bulk) and a **possible rubber stamp** with the rules that fired. Evidence, never a penalty (ADR 0033, `docs/review-quality.md`).
- Grants kept by the same reviewer three or more reviews running are noted.
- **Delegate** undecided items to another reviewer and **record reminders**, both ledgered.
- Completed-review reports are now `adjudicator.access-review.v2`, with risk levels and the quality summary; writs list each review in the period with its flags.
- **Fixed:** on narrow screens the top bar could push past the edge with a long section name.

## v3.0.0 — "Notarised" (released 2026-12-13)

Proof that doesn't depend on trusting the owner: Merkle checkpoints, independent timestamps, writs that verify themselves in a browser, OSCAL in and out, and auditors' request lists answered from the ledger.

### v3 M0: Plan and Maester 3.0
- `docs/roadmap/v3-plan.md`: where v2 is weak, a competition re-check, milestones and bars.
- **Maester 3.0:** a test that runs per object (a family such as MT.1033, once per user) is one result, failing if any instance failed, with every instance in the detail. `NotRun` rows don't count; a `NotApplicable` skip is not applicable (parser `maester-2`, ADR 0022).
- **Fixed:** with Maester 2.x, rows repeating the same test ID kept only the last one, so one user's failure could be hidden by another's pass. They're rolled up the same way now.
- Check titles are scrubbed of UPNs/emails and GUIDs before they're stored, since titles are shared by every tenant.

### v3 M1: Merkle checkpoints
- **Checkpoints:** signed Merkle tree heads over the ledger (RFC 9162). Prove one entry with a short inclusion proof instead of the whole ledger, and prove a later checkpoint extends an earlier one (ADR 0023).
- `adj ledger checkpoint`, `adj ledger proof SEQ`, a Checkpoints panel on the Ledger screen, and API routes. `adj ledger verify` recomputes every checkpoint's root. The demo ends with a checkpoint.

### v3 M2: Independent timestamps
- **Opt-in RFC 3161 timestamps** on checkpoints from a TSA you choose (`ADJ_TSA_URL`, `ADJ_TSA_ROOTS`). Only the checkpoint's 32-byte hash is sent. Tokens are verified before they're stored and re-verified offline (`adj ledger timestamp`, `adj ledger verify-timestamps`, the Ledger screen) (ADR 0024, `docs/timestamps.md`).
- The demo's checkpoint is timestamped by a fictional in-process TSA.

### v3 M3: Writs that verify themselves
- **Writ format `adjudicator-writ/2`:** each ledger entry in a writ carries a Merkle proof to a signed checkpoint made at export, and other tenants' entries are left out entirely (only a count remains). With a TSA set, the checkpoint is timestamped and the token travels in the writ, with the `openssl ts -verify` command in its README (ADR 0025).
- **Verify in a browser:** `verify.html`, in every writ and on the site at `/verify/`, runs the same checks as `verify.py` with no network and no install. CI checks the two agree, message for message, on good and tampered writs.
- `verify.py` still verifies older `/1` writs.
- **Fixed:** `verify.py` split ledger lines on Unicode line separators as well as newlines, so an entry whose text contained U+2028 could fail to verify.
- The sample writ is regenerated in the new format, timestamped by the demo's fictional TSA.

### v3 M4: OSCAL out
- **OSCAL 1.2.3 Assessment Results and POA&M:** every writ now carries `oscal/assessment-results.json` (a finding per control, observations per check and document, evidence hashes) and, when anything is open, `oscal/poam.json` (open risks, and active exceptions as approved deviations with deadlines). Also `adj export oscal`, `GET /api/writs/oscal` and links on the Writs screen (ADR 0026, `docs/oscal.md`).
- Statuses map to OSCAL without overclaiming: only a current Satisfied is "satisfied". Every export is validated against the official OSCAL schemas in CI.

### v3 M5: OSCAL in, and crosswalks
- **Import any OSCAL catalog** as a framework, optionally narrowed by a profile: for example SP 800-53 rev5 with its Low, Moderate or High baseline (`adj catalog import-oscal`). Recorded in the ledger (ADR 0027, `docs/oscal.md`).
- **Crosswalks:** import an OSCAL mapping between two frameworks (`adj catalog import-crosswalk`) and checks approved for one framework count for the related controls of the other, as **derived** mappings that say why, follow the approvals they come from, and never override your decisions.
- **Fixed:** the shipped CSF 2.0 catalog had "incident- related" in RC.RP-06, from the PDF extraction. Found by checking it against NIST's own OSCAL catalog, which a test now does.

### v3 M6: Evidence request lists
- **Requests screen:** import an auditor's evidence request list (.csv or .xlsx), confirm the controls and documents Adjudicator suggests for each request, and see each one as **Provided**, **Partial** or **Missing**, with each control's own status beside it (ADR 0028, `docs/requests.md`).
- Export the answered list as .xlsx or .csv; every writ carries the answered lists too. Imports and decisions are ledgered; request text is redacted.
- `adj requests import|show|export`. The demo includes a fictional request list.

### v3 bars and release
- The year benchmark now measures checkpoints, proofs, timestamps and a 90-day writ: a checkpoint over 3,289 entries takes 12 ms, one inclusion proof 9 ms, and the whole ledger verifies in 0.8 s (`docs/benchmarks.md`).
- Writs include every evidence request list for the tenant, answered as of the end of the period (auditors usually send theirs after it).
- README, site ("Verify in your browser"), features, screenshots and the sample writ show v3. Versions 3.0.0.

## v2.0.0 — "Many Witnesses" (released 2026-12-13)

### v2 M0: Roadmap mode
- `docs/roadmap/ROADMAP.md` (v2-v10) and `docs/roadmap/v2-plan.md`. Phases 13-16 are folded into the roadmap.

### v2 M1: Prowler importer
- Import Prowler's Microsoft 365 results (`prowler m365 -M json-ocsf`) in the web app, the CLI (`adj import prowler`) and over HTTP. Findings are rolled up to one result per check; muted findings are kept as the owner's omission, never a pass (ADR 0017).
- Prowler's CIS Microsoft 365 7.0 mappings ship as curated mappings to the CIS catalog (IDs only).
- The collector script runs Prowler with `-Tool Prowler` or `-Tool All`.
- Prowler appears on the overview and in writs only for tenants that have Prowler runs.

### v2 M2: Current scanner versions
- **Maester multi-tenant reports:** a `Merge-MtMaesterResult` file imports as one run per tenant, stored once (ADR 0018). Uploads into a chosen tenant, and ingest-token uploads, take only that tenant's run.
- A **supported versions** table in `docs/importing.md`, generated from the parser contract fixtures and checked by a test. ScubaGear 2.0 (including Power BI and Power Platform) and Maester 1.x and 2.1 are covered.

### v2 M3: Microsoft TCM collector
- `adj collect tcm` reads Microsoft Tenant Configuration Management monitors, baselines and drifts, read-only, with `ConfigurationMonitoring.Read.All` (ADR 0019, `docs/tcm.md`).
- Every drift is kept for good, after Microsoft deletes it: opened, fixed, and gone (with the reason, such as a baseline change) are ledger entries, as are baseline changes.
- A **Drift** page in the Evidence group. One check result per baselined resource type, with curated NIST CSF 2.0 mappings; TCM counts toward a control only for tenants that collect it.
- The demo includes TCM collections.

### v2 M4: Multi-tenant portfolio
- A **Portfolio** screen: every tenant on one page, the ones that need attention first, with control counts per status, last collection per source, configuration drift, unreviewed privileged access and the last writ. No score (ADR 0020).
- A **tenant switcher** in the top bar. Every screen follows it; "All tenants" lists runs and ledger entries across tenants. Choices can be shared as `?tenant=` links.
- Requests without `tenantId` use the first tenant by name instead of failing when there are several tenants.
- Tenant isolation is tested on every tenant-scoped read.
- The demo has two more fictional tenants: Larchmont Legal LLP and Ostrander Precision Manufacturing.

### v2 M5: Witness agreement
- A new status, **Conflicting**: two tools test the same setting and their fresh results disagree. Both results are shown side by side; neither takes precedence. A clear failure stays Failing and names the disagreement (ADR 0021, `docs/statuses.md`).
- Witness groups in `catalogs/witnesses/witnesses.yaml`: legacy authentication, MFA for all users and MFA for admins, across Maester, Prowler and ScubaGear, each with its sources.
- A **Witnesses** panel on every docket, a **Disagreements** screen with a CSV download, and Conflicting counts on the overview, portfolio, timelines and writs.
- Fixed: Prowler and TCM checks now count towards a control only once they have reported a result for the tenant, so TCM resource types nobody baselines no longer make controls Partial. TCM's older `microsoft.aad.*` spelling is read as `microsoft.entra.*`.

### Release (v2 bars)
- Hypothesis fuzzing for the Maester multi-tenant and TCM parsers, alongside the existing ScubaGear, Maester and Prowler fuzzing.
- The TCM story test verifies the signed ledger and every stored collection after Microsoft deletes a drift.
- A benchmark (`scripts/bench/import_year.py`, `docs/benchmarks.md`): a year of daily runs for 3 tenants from 3 scanners (3,285 runs) imports in 55 s on SQLite and 66 s on PostgreSQL on a 2-CPU runner; the whole ledger verifies in 0.8 s. Targets: 180 s, 5 s.
- Screenshots of the portfolio, a Conflicting control, the Drift page and Disagreements; a Screenshots workflow regenerates them with the demo's clock.
- Releases are published by a workflow from `docs/releases/<tag>.md`.
- README, features, site and demo updated. Versions bumped to 2.0.0.

## v1.1.1 — "Brand and live demo" (released 2026-11-30)

A brand, a public website with a live read-only demo, and a tighter README. No change to how Adjudicator handles evidence.

### Phase 12B: Brand, live site and launch polish
- **Licence:** MIT (`LICENSE`), copyright Daniel Guillaumont, declared in `pyproject.toml` and `package.json`.
- **Brand kit** (`docs/brand/`):
  - an original wax-seal mark pressed with three chain links (the signed, hash-chained ledger);
  - the Excommunicado sub-mark (the same seal, cut through);
  - the wordmark in Cormorant Garamond, the favicons and a 1280×640 social preview;
  - `brand.md` (palette, type, do and don't, plain labels for themed terms).

  Generated by `scripts/brand/`. The web app's sidebar and favicon now use the seal.
- **Website** (<https://danielguillaumont.github.io/adjudicator/>):
  - static HTML and CSS with self-hosted fonts and no CDN;
  - a strict CSP on every page; dark by default with a light toggle;
  - a status ticker whose version is filled in at build time;
  - "Measured, not claimed" numbers computed from the repository on every build, each linked to its source.
- **Live demo** (`/demo/`):
  - the real web app as a static export (`ADJ_STATIC_DEMO=1`), reading API responses recorded in CI from a seeded API on PostgreSQL;
  - the API's clock is fixed with libfaketime, and the browser's clock is frozen to the same moment;
  - every write is disabled with "Read-only demo — run it locally to try this", and a banner says "Fictional data · read-only demo";
  - no request leaves the site.
- **Sample writ page** (`/sample-writ/`): the report, the zip, how to verify it with `python verify.py`, and the public key ID.
- **Pages workflow** (`.github/workflows/pages.yml`):
  - builds and checks the site on pull requests and deploys it from `main`;
  - least-privilege permissions, actions pinned to commit SHAs, `persist-credentials: false`;
  - checks: internal links and anchors, README and docs links, fictional data only, and axe (WCAG 2.2 A/AA plus best practice, zero violations) with no console errors and same-origin requests only.
- **README:** a shorter structure with badges, a links row, a mermaid diagram, measured numbers and the roadmap. The detail moved to `docs/features.md`.
- **Accessibility fix:** the overview's "Recent drift" table no longer shares its landmark name with its section.

**Dev-only dependencies** (`scripts/brand/requirements.txt`): `fonttools==4.69.1` outlines the wordmark from the OFL font; `brotli==1.2.1` lets fontTools read WOFF2.

### Release
- Fixed two CodeQL alerts from Phase 12B:
  - the site build now finds inline scripts with `html.parser` rather than a regex (the CSP hashes are unchanged);
  - a test's URL pattern is anchored.
- Repository metadata: the description, the homepage (the live site) and 20 topics.
- Versions bumped to 1.1.1. Screenshots regenerated.

## v1.1.0 — "Excommunicado" (released 2026-11-30)

Access reviews for every Entra tenant, not just the ones with Entra ID P2. Excommunicado takes read-only identity snapshots from Microsoft Graph and runs access reviews with deterministic recommendations. It generates the revocation script, verifies each revocation in the next snapshot, and records every step in the signed ledger. It also flags privileged access granted since the last review. The demo data is fictional.

### Highlights
- **Excommunicado (access reviews):** keep or revoke each grant, with recommendations and offline reviewer sheets. New access since a review shows as unreviewed. A completed review is evidence for PR.AA-05, CC6.2/CC6.3 and A.5.15/A.5.18.
- **Excommunication (approved revocations):** a generated PowerShell script with guardrails in code, verified by the next snapshot. Direct execution is opt-in, CLI only.
- **Identity snapshots:** read-only Microsoft Graph collection with certificate or device-code sign-in. Data the licence doesn't provide is unknown, never inferred.
- **Continuous collection and alerts:** a PowerShell collector with upload-only ingest tokens, optional owner sign-in, and alerts to Teams or webhooks.
- **Period coverage:** a daily timeline per control. Days without a run are unknown.

### Release
- README: an Excommunicado section and the release GIF (`docs/excommunicado.gif`): from the new Global Admin alert, through a review and its revocations, to verification in the next snapshot.
  - It is recorded by `npm run release-gif`, then `scripts/demo/make_gif.py --release v1.1`.
  - The GIF adds a fictional day-95 snapshot, derived in code from the day-88 recording (`scripts/demo/later_snapshot.py`). It is used only there; the demo itself is unchanged.
- The sample writ was regenerated. It now includes the period-coverage table and the completed access review as PR.AA-05 evidence, and has key ID `225b6e0849af2b32`. Screenshots were regenerated.
- Versions bumped to 1.1.0.


### Phase 12: Continuous collection and alerts
- **Collector script** (`collectors/Invoke-AdjudicatorCollection.ps1`, Windows PowerShell 5.1 and PowerShell 7):
  - runs Maester and/or ScubaGear with your existing sign-in, then uploads the JSON results;
  - the token comes from a DPAPI-protected file or `ADJ_INGEST_TOKEN` and is never printed;
  - HTTPS is required except to this machine;
  - it stops at the first failed upload with the API's reason;
  - Pester tests run on both PowerShell editions in CI.
- **Ingest tokens** (Setup → Collection):
  - shown once and stored as an Argon2 hash;
  - scoped to `runs:write` for one tenant;
  - revocable, and creating and revoking are ledgered;
  - a token can only call `POST /api/ingest/runs`; everything else is refused.
- **Scheduling guides** for Windows Scheduled Tasks and cron (collection, identity snapshots, alerts), and an example GitHub Actions workflow that uses OIDC (workload identity federation), so there is no client secret.
- **Optional owner sign-in** (`ADJ_REQUIRE_LOGIN=1`, `adj owner set-password`):
  - Argon2id; server-side sessions (12 hours, 2 hours idle);
  - `HttpOnly` / `Secure` / `SameSite=Strict` cookies and a CSRF token on writes;
  - a fresh session on every sign-in (no fixation);
  - failed sign-ins are rate-limited;
  - `adj serve` refuses a non-loopback address without sign-in.
- **Alerts** (Setup → Alerts) to generic JSON webhooks and Microsoft Teams (Workflows; an Adaptive Card):
  - kinds: new privileged access since the last access review, drift, stale rulings, overdue access reviews, app credentials expiring within 30 days;
  - each alert is sent once per channel, in one digest;
  - failed deliveries are retried on the next run;
  - "Current alerts" is a dry run, and "Send test" marks nothing;
  - webhook URLs are never shown again, logged or ledgered;
  - payloads carry redacted data only;
  - `adj alerts run [--dry-run]` to schedule.
- **Dependencies:** `argon2-cffi==25.1.0` (Argon2id hashing for the owner password and ingest tokens). Dev only: Pester 5.7.1, downloaded once by `collectors/tests/Run-Tests.ps1` and checked against a pinned SHA-256.

### Phase 11: Remediation ("excommunication")
- **Excommunication (approved revocations).** Completing an access review plans one revocation per revoke decision, against the latest identity snapshot. A completed review shows each one as "Revoked (pending verification)", "Revoked (verified)", "Revocation not observed", "Blocked" (with the reason) or "Failed".
- **Generate, don't execute (default).** Download a reviewed PowerShell script (Microsoft Graph PowerShell SDK, Windows PowerShell 5.1 and PowerShell 7).
  - It has one commented block per decision and supports `-WhatIf`.
  - It checks the tenant and the signed-in operator, counts Global Administrators live, and stops at the first unexpected error, listing what was and wasn't done.
  - The download is an explicit opt-in, because it holds real object IDs. It is ledgered by hash and never stored.
- **Guardrails, enforced in code:** never remove the last enabled Global Administrator; never touch break-glass accounts; never act on the operator's own account; never delete or disable an account, group or app (an allow-list of six removal requests; memberships only by `/$ref`); stop at the first unexpected error.
- **Verification:** every new identity snapshot settles open revocations: gone means verified, still there means not observed. Each change is ledgered.
- **Optional direct execution** (`adj remediate dry-run` / `execute`), CLI only. It needs:
  - `ADJ_ENABLE_REMEDIATION=1`;
  - a separate write-capable app registration, never the reader;
  - a dry run of the same plan within 24 hours;
  - the tenant's primary domain typed back.

  It is tested only against mocked Microsoft Graph.
- **`adj remediate plan | script | verify`** for the default path.
- **Permissions:** the remediation app's least-privileged permissions are listed with reasons in `docs/graph-permissions.md`, checked against Microsoft Learn.
- **Demo:** the Autumn review now also revokes the referrals guest who left on day 75. The day-88 snapshot verifies that revocation and shows the other seven as not observed. The demo ledger now has 185 entries.
- **Dependencies:** none added.

### Phase 10: Review campaigns
- **Access reviews (campaigns).** Choose what to review:
  - privileged roles;
  - other roles;
  - guests;
  - app permissions;
  - chosen groups.

  Name a reviewer for each, and set a due date. Items are frozen from the latest identity snapshot.
- **Review workspace:** items on the left, and the account's facts and recommendations on the right.
  - **K**, **R** and **N** record keep, revoke and needs info.
  - Revokes, and keeping privileged access, need a justification.
  - Bulk decisions still give one ledger entry per item.
- **Recommendations** come from eight deterministic rules, each explained in one sentence and documented in `docs/review-rules.md`. They never guess at sign-in or PIM.
- **Offline reviewer sheets:** export a reviewer's items to Excel or CSV and import the filled-in sheet. Each row is HMAC-checked, and one edited or foreign row refuses the whole file.
- **Completion** freezes the decisions, stores a redacted report, and attaches it as evidence to NIST PR.AA-05, SOC 2 CC6.2 and CC6.3, and ISO 5.15 and 5.18. The report appears in dockets and writs.
- **Coverage:** the Campaigns screen and the Overview show grants that are unreviewed since the last review, and reviewed grants that have since changed (stale).
- **Review settings:** partner domains, break-glass accounts and the Global Administrator limit.
- **Demo:** a completed "Autumn access review" on the day-45 snapshot. The demo ledger then had 176 entries.
- **Dependencies:** `defusedxml` added, for safe XLSX parsing; `types-defusedxml` for type checking.

### Phase 9: Identity snapshots from Microsoft Graph
- **`adj collect identity`** takes a read-only snapshot of a tenant through Microsoft Graph:
  - users and guests;
  - directory roles, including PIM eligibility where the licence allows;
  - groups, with their members and owners;
  - enterprise apps, with their app permissions and delegated grants;
  - app registrations, with their owners and credential expiry dates.
- **Sign-in** uses a certificate on an app registration, or a device code with your own account. Client secrets are not supported. The permissions are documented, with a reason for each, in `docs/graph-permissions.md`.
- **Partial and unknown data:** a snapshot that couldn't read a section is marked **partial** and names the missing permission. Data the licence doesn't provide (sign-in activity, PIM) is **unknown**, with the reason, and never shown as "never signed in".
- **Snapshots screen** (under Excommunicado · Access reviews) shows:
  - privileged roles and who holds them;
  - apps with high-privilege permissions, missing owners or expiring credentials;
  - guests by home domain;
  - the access added and removed between any two snapshots.
- **Redaction:** people are shown as the same `user-…` tokens used in Maester details. `adj identity whois` resolves a token on the local machine only.
- **Ledger:** each snapshot is stored once, hashed and recorded as an `identity.snapshot` entry.
- **Demo:** the fictional demo has three recorded snapshots of Harbourline (days 1, 45 and 88), including a new Global Administrator on day 70. The demo ledger now has 104 entries.
- **Dependencies:**
  - `msal` added, for certificate and device-code sign-in;
  - `httpx` is now a runtime dependency, for the Graph client;
  - `respx` added for tests.

### Phase 8: Timeline and period coverage
- **Dockets: Over the period.** Each docket shows:
  - a strip of daily statuses for any period (default: the 90 days ending on the viewed day);
  - measured coverage ("Satisfied on 78 of 90 days · Stale 3 · Partial 4 · Unknown 5");
  - the unknown days;
  - every mapped check change, linked to the run before and the run that changed.
- **A day has a status only if a tool with checks mapped to the control ran that day.** Every other day is Unknown and never counted as satisfied. A satisfied day on stale evidence counts as Stale.
- **Writs** gain a coverage table, plus `coverage` and `dailyStatus` per control in `controls.json`.
- `GET /api/dockets/{framework}/controls/{ref}/timeline?from=&to=`.
- Drift events now carry the previous run's ID.

## v1.0.0 — "Ledger" (released 2026-11-30)

Adjudicator's first release. It turns Maester and ScubaGear output for a Microsoft 365 tenant into a tamper-evident evidence history, maps it to five frameworks, and exports signed evidence packs that an auditor can verify offline. Everything runs locally. The demo data is fictional.

### Highlights
- **Imports:** ScubaGear and Maester output is imported and redacted on import.
- **Ledger (evidence history):** append-only, hash-linked and Ed25519-signed (`adj ledger verify`).
- **Dockets (a control and its evidence):** named statuses with reasons, and a **View as of** date for any past day.
- **Rulings (attestations) and exceptions:** a ruling goes stale when its evidence changes.
- **Writs (evidence packs):** a signed zip with a self-contained report and a standalone `verify.py`.
- **Frameworks:** NIST CSF 2.0 and CISA SCuBA with full text; CIS, ISO 27001 and SOC 2 as IDs and short neutral titles.

### Release
- **Dockets:** a **View as of (UTC day)** field shows statuses, rulings and evidence as they were at the end of any past day. The view is read-only. The docket header now shows when its ruling is stale.
- **Fix:** a stale ruling's reason now dates a change from when the new outcome began, not from the latest run. For example, MFA off since 1 October now reads "changed from pass to fail on 2026-10-01" every day after, not the date of the latest failing run. The sample writ was regenerated.
- **Fix:** ledger links are always underlined, so they can be told apart without colour.
- README rewritten. Added the demo GIF (`scripts/demo/make_gif.py`), the threat model for v1.0 (`docs/threat-model.md`) and the `docket-drift` screenshot.

### Phase 0: Reset and rebrand
- Rebuilt the repository as **Adjudicator**, a tamper-evident evidence ledger for Microsoft 365, with **Excommunicado** (access reviews) to follow. The career modules are removed; they remain in history and the `continental-final` and `v0.3.0` tags.
- Renamed the Python package to `adjudicator` with `adjudicator` / `adj` CLI entry points; product naming lives in `branding.py` and `branding.ts`.
- Kept the reusable engine as pure modules: `provenance.py`, `reviews.py`, `grounded_extraction.py`.
- One-command start: `docker compose up` runs PostgreSQL, the API and the web app on `127.0.0.1` with new volume names; `ADJ_DEMO=1` seeds the fictional demo.
- Added `scripts/check.ps1` / `scripts/check.sh` and CI for ruff, mypy, pytest, bandit, pip-audit, ESLint, web tests, Next.js build, npm audit, CodeQL, a name check and a fresh-clone Compose smoke test.
- ADRs 0001–0003; design system and principles rewritten for Adjudicator; `docs/statuses.md` and `docs/development.md` added.

### Phase 1: Domain model and fixtures
- New domain model and Alembic baseline: tenants, content-addressed artifacts, collection runs, checks and results (with owner overrides), frameworks, controls, mappings, rulings, exceptions and ledger entries. Works on SQLite and PostgreSQL; migrations are tested up and down on both.
- Deterministic fixture generator for the fictional Harbourline Dental Group: 90 days of Maester and ScubaGear output with an MFA drift, a legacy-auth exception, a collector outage and a privileged-access warning.
- Parser contract fixtures: a trimmed CISA ScubaGear 2.0.0 sample (CC0) and hand-written Maester 2.1 and 1.x results.

### Phase 2: Importers
- Import ScubaGear and Maester results from the new **Import results** screen, `adj import scubagear|maester PATH` or `POST /api/runs`. Re-importing the same file is a no-op with a clear message.
- Raw files are kept, content-addressed and owner-only; they are never shown in the UI.
- Check details are redacted before storage: UPNs, emails, object IDs and IPs become stable per-tenant tokens.
- ScubaGear owner overrides (Omitted, Incorrect result) are kept alongside the tool's original result.
- Files that aren't the chosen tool's output are refused with the reason; uploads are capped at 50 MB.
- `adj demo seed --apply` imports the fictional Harbourline story.
- The API refuses writes without the `X-Adjudicator-Client` header and requests for unknown hosts.

### Phase 3: Evidence ledger
- New **Ledger** (evidence history): every import and new tenant is recorded in an append-only, hash-linked chain signed with a key generated on this machine.
- `adj ledger verify` and the Ledger screen check every link, signature and stored file, and name the first entry that doesn't verify.
- The database refuses updates and deletes of ledger entries (triggers on SQLite and PostgreSQL), and so does the application.

### Phase 4: Frameworks and mappings
- Ships five framework catalogs. NIST CSF 2.0 and CISA SCuBA include full text. CIS Microsoft 365, ISO/IEC 27001:2022 and SOC 2 ship as IDs with short neutral titles only, and their licensed text is never included.
- `adj catalog import-text` attaches your own licensed text to those IDs on your machine only.
- Curated mappings link every fixture check to NIST CSF 2.0, each with a one-line reason. ScubaGear and Maester CIS checks also map to their own SCuBA or CIS item automatically.
- New **Frameworks** screen: browse controls and their mapped checks, and approve or reject suggestions. Every decision is recorded in the ledger.
- Optional AI mapping suggestions (Anthropic or OpenAI, off by default). They need consent for each request, send no tenant data, and are rejected unless every quote appears word for word in the control. They wait for your approval.
- `adj catalog validate|sync|list`. `adj db upgrade` now also loads the catalogs, and works on a fresh clone without a `data/` folder.

### Phase 5: Dockets, rulings and exceptions
- New **Dockets** screen (a control and its evidence): a control navigator with status filters (Failing, Partial, Stale, No evidence, Excepted, Satisfied) and search. Each control shows its text, mapped checks with their latest result and last 30 runs, manual evidence, the ruling and exceptions.
- Control statuses follow `docs/statuses.md` exactly: named, with reasons, no scores. They can be computed for any past moment (`?at=`), and a gap in collection shows as **Stale**, never as passing.
- **Rulings** (attestations) record a decision and a note against a fingerprint of the evidence. They go stale when a check's outcome changes, a mapping or file changes, or the freshness window ends, and the reason names the check and the day.
- **Exceptions** need a justification, an owner and an expiry of at most 365 days. Expired exceptions drop off on their own and stay listed as expired. The demo includes the story's legacy-authentication exception.
- Attach PDF or PNG evidence to a control (up to 20 MB, identified by its bytes). Rulings, exceptions and files are all recorded in the ledger.
- End-to-end tests (Playwright) in CI: open a failing control, add an exception, see the status change and the ledger entry.
- Fixes: CI steps now fail when a piped command fails, and the Import, Frameworks and Dockets screens no longer scroll sideways on phones.

### Phase 6: Overview and design pass
- New **Overview**. For each framework it shows how many controls are in each status, and each count links to those controls. It also shows each tool's latest run and its age, how many of the last 30 days had a run (the rest are unknown), recent drift, stale rulings (attestations), and exceptions that are expiring or recently expired. There is no score.
- New **Runs** screen: every imported run, its redacted results, and what changed against the previous run or any other run of the same tool. Also available as `GET /api/runs/{id}/diff` and `GET /api/overview`.
- Ledger rows link to the run, control or framework they are about.
- Accessibility:
  - Every screen is checked with axe-core in CI, at desktop and phone width.
  - Primary buttons now meet contrast (dark text on gold).
  - Quiet text is a little lighter and meets WCAG AA on every surface.
  - Wide tables can be scrolled from the keyboard.
- `npm run screenshots` captures identity-verified screenshots of every screen from the demo into `docs/screenshots/`.

### Phase 7: Writ (evidence pack)
- New **Writs** screen and `adj export writ`. Each export is a signed zip for one framework and period, containing:
  - a self-contained report (`summary.html`);
  - redacted check results and attached documents per control;
  - rulings and exceptions;
  - the ledger chain from entry 1, with other tenants' entries sealed;
  - a manifest of every file's SHA-256, signed with the ledger key.
- Every export is recorded in the ledger (**Writ exported**).
- `verify.py` (inside every writ) and `adj verify` check a writ offline with only Python and `cryptography`. Any changed, missing or extra file fails verification and is named. `--key-id` pins the signer; `adj ledger key` prints the ID to give auditors.
- Redacted by default, including ruling notes and exception justifications. Raw tool output is included only on request, with a warning.
- **Preview the summary** shows the report before exporting, with a strict Content-Security-Policy.
- The demo now records a ruling on NIST CSF PR.AA-03 on day 25, which goes stale when the MFA drift starts on day 31. The demo ledger has 101 entries.
- A sample writ from the demo is in `docs/sample-writ/`.

## v0.3.0 — Evidence Match (The Continental)

- Slice 3E2B (release candidate): align desktop/mobile version labels, package metadata and recruiter-first README; add the opt-in, manually reviewed fictional screenshot publication workflow and release-candidate checklist. The Git tag and GitHub release remain pending final acceptance.
- Slice 3E2A: add a bounded browser network diagnostic for the three local Dossier GET requests and reusable screenshot branch handling. A development capture saw one canceled `net::ERR_ABORTED` request and succeeded after a read-only retry; a production-mode capture had zero failed requests or retries. This suggests a development lifecycle effect, not a proven root cause.
- Slice 3E1: add release acceptance checks and repeatable, identity-verified full-page fictional Dossier screenshots. Validation recorded 126 backend tests, 111 frontend tests, 13 read-only API checks, stable database record counts and independent screenshot-readiness tests; release images require separate human review.

- Slice 3D2: added user-controlled Evidence Match review decisions in Dossier, with explicit supporting/not-relevant reasoning, saved/stale status, safe editing and removal, and reconciliation after ambiguous request failures. Distinguishes candidate discovery from owner-reviewed decisions. Twelve new frontend contract tests; no schema, provider, or dependency changes.

- Slice 3D1: added owner-reviewed supporting/not-relevant decisions for requirement/evidence candidates, clear owner-authored notes, stale-fingerprint detection, explicit reversal and deletion, and an additive PostgreSQL migration. Existing candidate previews remain read-only and unchanged; the review UI is planned for 3D2. No independent verification, fit score or model call.

- Slice 3C1: added an interactive, read-only Evidence Match workspace in saved Dossiers. It presents requirement navigation, explicit candidate/review-needed outcomes, linked project/evidence records, source-safe external links, and request/version failure handling. Frontend regression tests cover schema, filtering and non-inferential language. No scoring, model calls, database writes or migrations.

- Slice 3A: read-only requirement-to-evidence candidate preview using literal saved Skill tags, with linked Project/Experience context, explicit unmatched states, no invented confidence or qualification claim, bounded results and regression tests. No model calls, new dependencies or database migration. The interactive match UI is a later slice.
- Slice 3B: added an opt-in, dry-run-first, repeatable terminal seeder for three clearly fictional opportunities, three demo projects, five unverified evidence records, and 15 requirements. The guard creates a private verified database backup before applying and leaves existing career records untouched. Added disposable API integration/safety tests. No migration or new runtime dependencies.

## v0.2.0 — Dossier (released 2026-11-08)

- Release scope: manual job intake, source-grounded optional extraction preview, explicit selective approval, durable source citations, and offline integration coverage. The provider is disabled by default; a live model has not been verified. Local-only and unauthenticated; no matching or application generation.


- Slice 2D3B: displayed persisted owner-approved metadata/technology citations in the Dossier, checked original-text SHA-256 and citation/value consistency before presentation, updated approval disclosures, and added offline full-API preview/approval/reload regressions plus frontend provenance tests. No migration, new dependency, or live model request.

- Slice 2D3A: added additive owner-reviewed source attribution records for approved metadata and technologies, exposed on Dossier API reads. Manual edits invalidate outdated citations; requirements continue to retain their own excerpts. Existing data is never retroactively labeled with invented citations, and no live AI verification is claimed.

- Slice 2D2: added opt-in selection and correction of individual AI preview suggestions, source-checked approval confirmation, guarded apply API integration, manual conflict visibility, result summaries, and uncertain-write recovery. No new provider configuration, migration or dependencies.

- Slice 2D1: added a source-fingerprint-checked, explicitly approved selection API for opportunity metadata, technologies and requirements. Existing manual values are preserved, duplicate requirements are skipped, and invalid citations reject the entire batch. No migration or model call.

- Slice 2C2: added an explicit-consent, review-only AI extraction panel in each Dossier, with source fingerprint verification, exact supporting excerpts, disabled-provider and timeout states, plus offline frontend tests. No draft persistence, database migration, or new dependencies.

Slice 2C1: added opt-in AI extraction previews for saved Dossier postings, an optional OpenAI Responses provider, strict grounded-output validation, refusal and failure handling, and offline API/provider tests. Previews do not modify opportunities or requirements; the provider is disabled without local configuration. No migration or additional dependency.

Slice 2B: added the responsive Dossier opportunity registry, paste-and-save intake, manual metadata editing, read-only original source, required/preferred requirement management, confirmation flows, and new navigation/API/frontend regression tests. No further backend migration, AI extraction, or match score.

Started v0.2 Dossier Slice 2A: additive Opportunity/Requirement schema, source-preserving API, required/preferred editable requirements, provenance validation, and disposable integration/migration tests. AI extraction and UI are later slices.

## v0.1.0 — Career Record Foundation (released 2026-11-07)

- Completed the v0.1 career-record foundation across Profile, Experience, Projects, Evidence, Skills and Certifications, including reusable relationships and navigable proof.
- Added a GitHub Actions workflow for backend regression, frontend tests, lint, production build, and production dependency audit.
- Bound the development PostgreSQL published port to localhost instead of all interfaces to reduce accidental network exposure.
- Local release validation (2026-11-07): 38 backend tests, 51 frontend tests, ESLint and Next.js production build passed; npm production audit reported 0 vulnerabilities. The local PostgreSQL schema matched revision `b7c2e49a1d03`.
- Release notes and explicit local-only security limitations are documented in `docs/releases/v0.1.0-rc.md`.

- Added Profile Management Slice 1B: responsive owner-entered professional identity workspace, local-only contact and portfolio links, profile API integration, target role validation, clear unconfigured/error/edit/success states, navigation and frontend regression coverage. No schema or backend changes.

- Added Profile Management Slice 1A (backend only): singleton career profile, validated identity/contact/summary/role targets, additive PostgreSQL migration, and disposable regression tests. No frontend destination, new dependencies, authentication or data seeding. Personal data must remain local until authentication exists.

- Added Certifications Registry Slice 1B: standalone responsive credential inventory/details, create/edit/delete workflows, calendar-based expiry status, Skill/Evidence linking, navigation, and frontend regression checks. No schema or backend changes; credential data and URLs remain owner-entered.

- Added Certification Registry Slice 1A (backend only): standalone credential records, issuer and optional date/URL fields, data-preserving Alembic migration, independent links to existing Skills and Evidence, and disposable API/migration regression tests. No new dependencies or frontend destination. Credential URLs are owner-supplied; issuer verification is not automated.

- Added Skills & Proof Slice 1A: read-only FastAPI skill inventory/detail endpoints based on existing normalized evidence relationships, a searchable/filterable Skills workspace and proof drill-down, status-aware summaries, navigation, and regression tests. No schema migration, new dependencies, or fabricated skill scores.

- Added Experience Registry Slice 1B: dedicated Experience navigation, responsive list/detail and create/edit forms, accomplishments, project/evidence linking, deletion safeguards, and frontend regression checks. No backend or schema changes.

- Added Experience Registry backend foundation: dated roles, employer details, highlights, independent project/evidence links, API CRUD, migration and disposable integration tests. Experience frontend is a subsequent slice.

- Added UX Foundation Slice 3B2: project-aware evidence creation, automatic attachment/return, explicit partial-failure recovery and workflow tests; no backend/schema changes.

- Added UX Foundation Slice 3B1: a dedicated project detail workspace, clearer project index, reusable create/edit form, and supporting-evidence management with desktop/mobile acceptance checks. Backend routes and database schema unchanged.

- Started UX Foundation Slice 3A: separate Overview, Projects and Evidence in navigation, clarify pages and project/evidence workflow, and extend screenshot capture coverage.

- Added the project registry and project-to-evidence linking workflow.
- Added project CRUD and link/unlink API routes backed by an additive PostgreSQL migration.
- Added a responsive project workspace with loading, empty, error and delete confirmation states.
- Added disposable SQLite integration tests for project integrity and existing evidence CRUD.
- Corrected mobile navigation's release label to v0.1.

v0.1.0 was tagged and released after backend/frontend CI checks passed.
