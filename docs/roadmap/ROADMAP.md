# Adjudicator roadmap: v2 to v10

Adjudicator v1.1.1 proves a Microsoft 365 tenant *was* secure over a period, and Excommunicado runs access reviews without Entra ID P2. This roadmap takes it from a strong portfolio project to the open-source tool an MSP, an IT lead or an auditor would install first.

Each major version follows the same pattern as Case Zero:
1. At the start of version N, write `docs/roadmap/vN-plan.md`. It opens with **"Where v(N-1) is weak"** (a table of honest weaknesses and why each matters), re-checks the competition (§2), and expands the outline below into milestones.
2. Each milestone is **one PR with tests**. Nothing merges unless CI and that version's **bars** pass.
3. Release `vN.0.0` with notes, screenshots and updated site/demo. Then start N+1.

The outlines below are a starting point, not a contract. When building or research shows a better path, change the plan in `vN-plan.md` and record why in an ADR.

---

## 1. Principles that don't change

- **Evidence over claims.** Every status, number and sentence traces to a ledger entry, a check result or a measured benchmark. No percentage scores except measured coverage.
- **Local-first and read-only by default.** Nothing leaves the machine unless the owner opts in, and then only what's stated (for example, only hashes for anchoring). Nothing writes to a tenant except Excommunicado remediation behind its flag and guardrails.
- **Run on top of the ecosystem, don't rebuild it.** Maester, ScubaGear, Prowler and Microsoft's own APIs produce the checks; Adjudicator makes them provable, comparable and audit-ready.
- **Unknown is a status.** Missing data, missing licences and gaps between runs are shown as unknown with the reason, never guessed.
- **Fictional data in everything public.** Harbourline Dental Group plus any new fictional tenants (§3 v2).
- **Runs on a 16 GB Windows laptop.** Every feature, test suite and benchmark must run on Daniel's laptop with only Docker Desktop and one PostgreSQL test container (§5).

---

## 2. Competitive landscape (checked 2026-12-12; re-check at the start of every version)

| Tool | What it does well | Where Adjudicator wins or must catch up |
|---|---|---|
| **Maester 2.1** (MIT) | 200+ M365/Entra tests; since 2.1, multi-tenant runs merged into one report with a tenant selector, plus Azure DevOps, MDE, Copilot Studio and entitlement management tests | No history, no signed record, no control status over a period, no sign-offs. **Catch up:** import merged multi-tenant reports; per-tenant portfolio (v2). |
| **CISA ScubaGear v2.0** (CC0, Oct 2026) | Direct REST calls for every product, Power BI coverage, consolidated baseline | Same gap as Maester. **Catch up:** v2.0 parser, consolidated baseline mapping (v2). |
| **Prowler (M365 provider)** (Apache-2.0) | CIS M365 Foundations 6.0 mapping (77 checks), JSON in OCSF format, paid cloud with dashboards | No ledger, attestation or period coverage. **Add:** OCSF importer, so Adjudicator sits on top of all three scanners (v2). |
| **Microsoft Tenant Configuration Management (TCM) APIs** (GA) | Snapshots, baselines, monitors (every 6 hours) and configuration drifts across Entra, Exchange, Defender; 800 resources/day; fixed drifts deleted 30 days after resolution | Native drift detection, but no long-term record, no control mapping, no auditor pack, and resolved drifts disappear after 30 days. **Add:** a TCM collector that preserves drifts as signed evidence forever (v2). |
| **Comp AI** (AGPL, open core) | Full GRC: policies, 500+ integrations, AI-generated automated tests, questionnaires, device agent | Broad but shallow on Microsoft 365; evidence is timestamped, not tamper-evident or independently verifiable. **Differentiate:** depth on M365 and Entra, cryptographic proofs, auditor-verifiable packs, OSCAL. Don't build policies, HR or vendor risk. |
| **CISO Assistant** (AGPL) | Multi-framework GRC, risk, audits, many catalogs | Manual evidence. **Interoperate:** OSCAL export (v3) instead of competing. |
| **Compliance-trestle / OSCAL Compass**, NIST OSCAL | Standard machine-readable catalogs, SSPs, assessment results, POA&Ms | Tooling, not a product. **Adopt:** OSCAL import/export as Adjudicator's interchange format (v3). |
| **Entra ID Governance access reviews** | Native reviews of groups, apps and roles | Needs P2 / ID Governance licences; one review per group or app. Commercial tools (ConductorOne, Zluri, Torii, Netwrix) are paid. Mature open-source access review tooling is essentially absent. **Lead:** this is Excommunicado's open lane (v4). |

**Positioning after v10:** "The evidence layer for Microsoft 365: every scanner's results and every access decision, signed, verifiable offline, mapped to the framework your auditor uses, and exported in the format their tools read."

---

## 3. Version outlines

### v2 "Many Witnesses": every scanner, every tenant
Full plan: `docs/roadmap/v2-plan.md`. Released as v2.0.0 (2026-12-13).
- Prowler OCSF importer; ScubaGear v2.0 and Maester 2.x merged multi-tenant report support.
- Microsoft TCM collector: snapshots, monitors and drifts preserved as signed evidence.
- Multi-tenant portfolio for MSPs: tenant switcher, portfolio overview, per-tenant keys and salts.
- **Witness agreement:** when two scanners test the same control and disagree, the control shows **Conflicting**, with both results side by side.
- Bars: parser contract tests for every supported tool version; 3 fictional tenants; import throughput benchmark.

### v3 "Notarised": standards and independent proof
Full plan: `docs/roadmap/v3-plan.md`. Released as v3.0.0 (2026-12-13).
- **OSCAL:** import catalogs and profiles (NIST SP 800-53 rev5 and CSF 2.0, public domain) and export **Assessment Results** and **POA&M** (failing controls plus exceptions), validated against the official NIST OSCAL JSON schemas in CI.
- **Merkle checkpoints:** periodic signed checkpoints over the ledger with **inclusion proofs**, so a single evidence item can be verified without the whole ledger. Property-tested.
- **Independent timestamps (opt-in):** RFC 3161 timestamp tokens on checkpoints from a configurable timestamp authority. Only the checkpoint hash leaves the machine. Offline verification of tokens.
- **Writ viewer:** a self-contained HTML writ that verifies signatures and Merkle proofs in the browser (WebCrypto Ed25519) with no network, plus the existing `verify.py`.
- **Evidence request lists:** import an auditor's request list (CSV/XLSX), map each request to controls and evidence, and track Provided / Partial / Missing.
- Crosswalks: NIST's published CSF 2.0 ↔ SP 800-53 mappings, so one result satisfies many controls.
- Bars: OSCAL outputs validate in CI; in-browser verification matches `verify.py` on every sample writ; tamper tests for proofs and tokens.

### v4 "Blood Oath": Excommunicado grows into identity governance
Full plan: `docs/roadmap/v4-plan.md`. Released as v4.0.0.
- **Workload identities:** service principals and app registrations with permission risk tiers (for example `RoleManagement.ReadWrite.Directory`, `Mail.ReadWrite`, `Application.ReadWrite.All`), owners, unused apps where sign-in data exists, secrets vs certificates, federated credentials.
- **Path to Global Admin:** a graph of who can become a Global Admin or another tier-0 role: role-assignable groups, group owners, app owners holding privileged app permissions, PIM-eligible assignments. Visual and exportable. Read-only.
- **Separation-of-duties rules as data** (TOML): toxic role combinations raise findings that feed reviews.
- **Risk-ranked reviews:** a deterministic risk score per grant (privilege tier, inactivity, guest, standing vs eligible, missing owner), with the reviewer queue sorted by it.
- **Review quality evidence:** a **rubber-stamp detector** (for example, 100% kept in under N seconds per item), reviewer history per principal ("kept 4 quarters in a row by the IT lead"), delegation, reminders and escalation.
- Bars: a 2,000-user fictional tenant fixture; labelled recommendation set with measured precision and recall; graph-path tests on hand-built tier-0 scenarios.

### v5 "Rules of the Table": your own checks, as data
Full plan: `docs/roadmap/v5-plan.md` (written; M0 next).
- **Custom checks as TOML/YAML** over collected data (identity snapshots, TCM snapshots, scanner results): fixed operators, no code execution, an `expect` block with records that must and must not match, `adj checks test`.
- **Graph-native evidence the scanners skip:** Conditional Access policy snapshots with a human-readable diff, authentication methods policy, Microsoft Secure Score history as trend evidence.
- **Evidence-as-code (GitOps):** mappings, exceptions, freshness windows and custom checks live in a Git repo; `adj policy sync` applies them, and the PR history becomes change-control evidence.
- **Policy documents:** attach policies with review cadences; overdue policy reviews show as stale.
- Bars: every built-in and sample custom check has passing `expect` tests; CA diff golden tests.

### v6 "Sanctuary": trust the tool itself
- **Install anywhere:** `pipx install` wheel, container images on GHCR, and a Windows-friendly path, all with checksums.
- **Supply-chain trust:** CycloneDX SBOM, GitHub build provenance attestations, signed images, `adj version --verify`, OpenSSF Scorecard in CI with a target score.
- **Key lifecycle:** key rotation with signed key-transition entries; optional signing with a key held in **Azure Key Vault** (Daniel's step to create the vault; code and tests use a mock).
- **Backup, restore and ledger export/import**, with verification after restore.
- **Scale:** a benchmark of 50 tenants × 365 days, with targets for import time, verify time and RAM on the laptop.
- Bars: release pipeline produces and verifies SBOM and attestations; restore round-trip test; benchmark targets met.

### v7 "Charon": an assistant with receipts
- **Read-only MCP server** (the old Phase 13): status, history, drift, reviews and ledger verification. No writes, ever.
- **Ask the ledger:** natural-language questions answered only from cited ledger entries; uncited answers are rejected.
- **Questionnaire answering** (the old Phase 16) with citations and an eval harness.
- **Control implementation statements:** cited drafts per control, exported as an OSCAL SSP draft.
- AI stays off by default, consent per request, redacted data only, with a fake provider for CI. Eval results are published with the date and model.
- Bars: citation-validity and answer-accuracy evals with thresholds; MCP mutation test.

### v8 "Bowery": go where the work happens
- **Microsoft Sentinel / Log Analytics output** via the Logs Ingestion API (drift, stale rulings, review outcomes), with KQL queries and a workbook in `integrations/sentinel/`. Daniel creates the workspace.
- **POA&M sync** to GitHub Issues (and an optional generic webhook format for Jira-style tools): failing controls become tracked items, and closing them requires evidence.
- **Exports:** a Power BI template over the read API; OSCAL handoff documented for CISO Assistant and compliance-trestle.
- Bars: integration tests against local mocks; KQL validated with a parser; no secrets in configs.

### v9 "Field Test": real tenants, messy data
- **The lab tenant run** (the old Phase 14) end to end: Maester, ScubaGear, Prowler, TCM, identity snapshots and a review campaign. Daniel's steps are listed in `docs/progress.md`.
- **Noisy fictional tenants:** churn, renamed policies, scanner upgrades mid-period, partial runs, licence changes, so the statuses are proven on messy data, not tidy fixtures.
- **Accessibility and language:** a WCAG 2.2 AA audit of the app and writ; **French (Canada)** UI and writ.
- Bars: the noisy-tenant suite with expected statuses; axe checks with zero serious issues; French snapshot tests.

### v10 "Flagship": prove it in public
- Threat model refresh, fuzzing of every parser (Atheris or Hypothesis, run in CI with a time budget), Semgrep rules for the project's own invariants (ledger append-only, no tenant writes outside remediation).
- A public, reproducible **benchmark write-up**: what Adjudicator adds over each scanner alone, with real (redacted) lab numbers.
- A 3-minute demo video script and recording plan, a case study page on the site, and a complete docs site.
- Bars: fuzzing clean for the time budget; Scorecard target met; every README and site claim linked to a test, benchmark or doc.

---

## 4. Rules for roadmap mode (merge these into CLAUDE.md in the first v2 PR)

- **Branches and PRs:** `vN-mK-short-name`, PR title `vN M K: <name>`. The PR body lists every acceptance criterion and bar with the test or command that proves it.
- **Releases:** `vN.0.0` after the last milestone of version N; patch releases (`vN.0.1`) for fixes. Each release updates CHANGELOG, README (only what changed), the site and the static demo, and adds release screenshots.
- **Plan first:** before the first milestone of a version, commit `docs/roadmap/vN-plan.md` (the "Where v(N-1) is weak" table, competition re-check with sources and dates, milestones, bars, out of scope).
- **Verify external facts** (API shapes, file formats, permissions, licences) against official documentation before building on them, and note the source in the ADR or plan. Never guess an API shape: build parsers from documented examples and mark any assumption.
- **Data leaving the machine is opt-in**, documented, and limited to what's stated (hashes for timestamping, redacted data for AI, configured outputs for Sentinel/webhooks).
- **New collectors are read-only.** Anything that needs tenant setup (TCM service principal, app permissions, Key Vault, Sentinel workspace) is Daniel's step: write the script and docs, add it to "Waiting on Daniel", build and test against fictional recorded responses, and continue.
- **Attribution:** commits, tags, releases, PRs and docs are authored by Daniel's configured git identity only. No Claude, Anthropic or AI attribution of any kind, no `Co-Authored-By` trailers, no "Generated with" lines.

---

## 5. Laptop rules (Daniel's machine: Windows 11, 16 GB RAM, i7-11370H)

- Run the local check **sequentially** (API lint/type → pytest SQLite → pytest PostgreSQL → audits → web lint/tests → web build → Playwright only if the web app changed). Never run the web build and Playwright at the same time.
- Use only the `adjudicator-test-pg` container for tests. Start containers you need and stop the ones you started when a milestone ends. Never stop, remove or use the ports of containers you didn't start (Jackal, Firedoor, Case Zero, Intelliguard and others).
- Keep benchmarks laptop-sized by default, with an env var for bigger CI runs.
- Before the context window fills, update `docs/progress.md` so a fresh session can resume from it alone.
- If memory runs low, stop the current step, record where you are in `docs/progress.md`, and say so. Don't retry in a loop.
