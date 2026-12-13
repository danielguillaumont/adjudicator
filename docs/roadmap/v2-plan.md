# Adjudicator v2 plan: "Many Witnesses" (every scanner, every tenant)

v1 proves one tenant's posture from two scanners. Real users don't look like that. An MSP looks after dozens of tenants, and a security team usually runs more than one scanner. Microsoft now detects configuration drift natively, but its records expire. v2 makes Adjudicator the place where **every witness** (Maester, ScubaGear, Prowler and Microsoft's own configuration monitors) testifies about **every tenant**, and where their disagreements are visible, not averaged away.

## Where v1 is weak

| # | Weakness | Why it matters |
|---|---|---|
| W1 | **Two scanners only.** Prowler's M365 provider (CIS M365 Foundations 6.0, OCSF JSON output) can't be imported. | Many teams already run Prowler across their clouds. Without it, Adjudicator is one more tool instead of the layer over all of them. |
| W2 | **Behind the latest scanner versions.** ScubaGear v2.0 (Oct 2026) changed collection to direct REST calls and added Power BI and a consolidated baseline. Maester 2.1 merges multi-tenant runs into one report. Neither shape is supported. | A parser that rejects the current version is a broken tool on day one. |
| W3 | **Microsoft's native drift data is ignored, and it disappears.** The Tenant Configuration Management (TCM) APIs are GA: snapshots, baselines, monitors every 6 hours and configuration drifts. But snapshots are deleted after 7 days, a fixed drift is deleted 30 days after it's resolved, and updating a monitor's baseline deletes its existing results and drifts. | That is precisely the evidence an auditor asks for months later. Adjudicator should be the permanent, signed record of it. |
| W4 | **One tenant at a time.** Every screen, key, salt and writ assumes a single tenant. | MSPs are the most likely users, and Maester itself now serves multi-tenant operators. |
| W5 | **Scanners are trusted blindly.** If Maester says pass and ScubaGear says fail for the same control, the latest import wins silently. | Disagreement between tools is itself a finding (a scanner bug, a licence gap, a setting that two tools read differently). Hiding it undermines the "evidence over claims" principle. |

## v2 milestones

Each milestone is one PR with tests. Nothing merges unless CI and the v2 bars pass.

### M1. Prowler importer (W1)
- Parse Prowler's JSON-OCSF output for the M365 provider (`prowler m365 -M json-ocsf`), versioned like the existing parsers (`prowler-ocsf-1`). Build it from Prowler's documented OCSF Detection Finding fields; record the Prowler and OCSF versions each fixture represents.
- Map status `PASS` / `FAIL` / `MANUAL` (and muted findings) to the outcome enum; record the choice in an ADR.
- Use the CIS 6.0 requirement IDs Prowler attaches to each finding to create **curated** mappings to the CIS catalog (IDs only, as today), flagged with their origin.
- Redaction, size limits, idempotent re-import and contract tests, as for the other parsers. Hand-written fictional fixtures.
- Collector script and docs: `Invoke-AdjudicatorCollection.ps1 -Tools Prowler` (or a separate documented command if Prowler runs better from Python on Windows).

### M2. Current scanner versions (W2)
- **ScubaGear v2.0:** parser version `scubagear-2`, verified against the v2.0 sample report (CC0; vendored trimmed copy with identifiers replaced, as in v1). Power BI product, consolidated baseline IDs, and any renamed fields. Keep `scubagear-1` working.
- **Maester 2.x multi-tenant:** import a merged multi-tenant report and split it into one run per tenant, matching tenants by tenant ID. Unknown tenants are offered for creation, never created silently.
- A **supported versions matrix** in `docs/importing.md`, generated from the contract tests, so it can't drift from reality.

### M3. Microsoft TCM collector (W3)
- New collector `tool = tcm`, **read-only**: list monitors, monitoring results and drifts, and fetch baselines and completed snapshot jobs through Microsoft Graph v1.0. Store each fetch as a hashed, ledgered artifact.
- **Preserve what Microsoft deletes.** A drift becomes a durable drift record with first-seen, last-seen and resolved-at times. When Microsoft deletes it 30 days after resolution, Adjudicator still has the signed record. Snapshots older than Microsoft's 7-day retention stay available in Adjudicator.
- **Baseline changes are ledgered.** If a monitor's baseline changes (which wipes Microsoft's results and drifts), Adjudicator records the change, keeps the earlier drift history, and marks the period around the change clearly.
- Map drifted resource types to controls (curated mappings; for example, Conditional Access and authentication methods resources to NIST CSF PR.AA). Unmapped drifts still appear on a **Drift** screen.
- Respect the documented limits (30 monitors, 6-hour cadence, 800 resources/day, 12 visible snapshot jobs) in the docs and in sensible polling defaults; never create or modify monitors or baselines.
- **Setup is Daniel's step:** TCM needs its service principal added to the tenant and permissions granted. Write `docs/tcm.md` with the exact steps and permission names, **verified against Microsoft's current "Set up authentication for Tenant Configuration Management APIs" page**, and add the item to "Waiting on Daniel". Build and test entirely against recorded **fictional** Graph responses (`respx`).

### M4. Multi-tenant portfolio (W4)
- Tenant switcher in the app shell, and a **Portfolio** screen: one row per tenant, with controls per status per framework, last collection age per source, open drift, unreviewed privileged access and next writ due. Sorted by what needs attention.
- Per-tenant isolation: redaction salts, ingest tokens, alerts and writs are per tenant (most already are; audit and test every path). Tenant-level ledger filtering, with one global chain or one per tenant (decide in an ADR, with verification cost in mind).
- **Three fictional tenants** in the demo: Harbourline Dental Group plus two new ones with different profiles (for example a 40-seat law firm on Business Premium and a 400-seat manufacturer on E5), each with its own scripted story.
- The static demo gains the portfolio view and a tenant switcher.

### M5. Witness agreement (W5)
- When two or more sources test the same control in the same period and disagree, the control shows a new status, **Conflicting**, with each source's result side by side and links to both runs. Precedence rules (if any) are explicit, documented and shown, never silent.
- A **Witnesses** panel on each docket: which sources cover the control, their latest results, and their freshness.
- A portfolio-wide **disagreement report** (CSV and screen), useful for finding scanner bugs and licence gaps.
- `docs/statuses.md` and the status property tests extended to cover Conflicting.

## v2 bars (all must pass before v2.0.0)

- Contract tests for every supported scanner version (ScubaGear 1.x and 2.0, Maester 1.x, 2.1 single and merged, Prowler OCSF), plus Hypothesis fuzzing of the new parsers.
- Status property tests cover every combination including Conflicting; no day without a run counts as satisfied.
- TCM tests prove that a drift deleted upstream remains in Adjudicator with its signed history, and that a baseline change is recorded.
- A laptop-sized benchmark: importing a year of daily runs for 3 tenants from 3 scanners finishes within a target recorded in `docs/benchmarks.md` (measure first, then set the target), and `adj ledger verify` stays under 5 s for the demo data.
- The demo, site and README show the portfolio and a Conflicting control; screenshots regenerated.

## Out of scope for v2

- Writing to any tenant (no TCM monitors or baselines created or changed, no Prowler remediations).
- A hosted multi-tenant SaaS, or per-customer logins. The portfolio is for one operator.
- Google Workspace (ScubaGoggles). Possible later; M365 depth first.
