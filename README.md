<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/lockup-light.svg">
    <img src="docs/brand/lockup-dark.svg" alt="Adjudicator" width="460">
  </picture>
</p>

<p align="center"><strong>Prove it was secure all quarter, not just today.</strong><br>
Tamper-evident security evidence for Microsoft 365, and Entra access reviews without P2.</p>

<p align="center">
  <a href="https://github.com/danielguillaumont/adjudicator/actions/workflows/ci.yml"><img src="https://github.com/danielguillaumont/adjudicator/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/danielguillaumont/adjudicator/releases/latest"><img src="https://img.shields.io/github/v/release/danielguillaumont/adjudicator?color=b89a5b" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-b89a5b" alt="Licence: MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12">
  <a href="https://danielguillaumont.github.io/adjudicator/"><img src="https://img.shields.io/badge/live%20site-online-6faf87" alt="Live site"></a>
</p>

<p align="center">
  <a href="https://danielguillaumont.github.io/adjudicator/demo/"><strong>Live demo</strong></a> ·
  <a href="https://danielguillaumont.github.io/adjudicator/">Website</a> ·
  <a href="https://danielguillaumont.github.io/adjudicator/sample-writ/">Sample evidence pack</a> ·
  <a href="docs/features.md">Docs</a> ·
  <a href="https://github.com/danielguillaumont/adjudicator/releases/latest">Latest release</a>
</p>

Adjudicator turns your Maester, ScubaGear and Prowler runs, and Microsoft's own configuration drift records, into a signed, hash-chained evidence history with timestamped Merkle checkpoints. It maps that history to NIST CSF, CISA SCuBA, CIS, ISO 27001, SOC 2 or any OSCAL catalog, shows every tenant you look after on one screen, answers auditors' request lists, and packs the evidence into a pack an auditor can verify offline, even in a browser. **Excommunicado** (access reviews) does Entra access reviews from Microsoft Graph, without an Entra ID P2 licence, ranked by risk, with every path to Global Administrator and every toxic combination laid out.

![The PR.AA-03 docket on 2 October 2026 in the fictional demo. MFA has been off since the day before, so the control is Failing, and the attestation recorded on 25 September is marked Stale with the reason.](docs/screenshots/docket-drift.png)

*The fictional demo on 2 October 2026. MFA was switched off the day before, so NIST CSF PR.AA-03 is Failing, and the ruling (attestation) recorded on 25 September is marked Stale, with the reason. [Open it in the live demo](https://danielguillaumont.github.io/adjudicator/demo/dockets/?framework=nist-csf-2&control=PR.AA-03&at=2026-10-02).*

## Why not just Maester or ScubaGear?

Adjudicator runs on top of them; it doesn't replace them.

- **They show today. Auditors ask about the period.** Adjudicator keeps every run and counts days without a run as unknown, never passing.
- **A folder of HTML reports proves nothing.** Every import, decision and export goes into an append-only, signed, hash-chained ledger (evidence history). Edits show up.
- **Checks aren't controls.** Dockets map results to framework controls, each with a named status and its reasons (Satisfied, Partial, Failing, Conflicting, No evidence, Stale, Excepted), not a score.
- **Scanners disagree.** When two tools test the same setting and their fresh results differ, the control says **Conflicting** and shows both, instead of quietly picking one.
- **Microsoft forgets drift.** Tenant Configuration Management deletes a fixed drift after 30 days, and every drift when a baseline changes. Adjudicator keeps them, signed.
- **Some things need a human.** Rulings (attestations) sit next to the automated evidence and go stale by themselves when that evidence changes.

## How it works

```mermaid
flowchart LR
  C["Collect<br/>Maester · ScubaGear · Prowler<br/>Microsoft TCM · Graph"] --> L["Ledger<br/>(evidence history)<br/>signed, hash-chained"]
  L --> D["Dockets<br/>(control and its evidence)<br/>named status, reasons"]
  D --> R["Rulings<br/>(attestations)<br/>and exceptions"]
  R --> W["Writ<br/>(evidence pack)<br/>verify.py, offline"]
```

Every step is appended to the ledger. More detail: [what Adjudicator does](docs/features.md).

## Many tenants, many witnesses (v2)

For MSPs and anyone looking after more than one tenant: a **Portfolio** puts every tenant on one screen, the ones needing attention first (failing and conflicting controls, quiet collectors, active drift, unreviewed privileged access), and a tenant switcher scopes every other screen.

![The Portfolio in the fictional demo: three fictional tenants, each with its control statuses, last collection per source, configuration drift and privileged access, sorted by what needs attention.](docs/screenshots/portfolio.png)

![A Conflicting control in the fictional demo: Prowler says the admin MFA policy isn't enforced (it was switched to report-only), Maester's test still passes, and the Witnesses panel shows both runs.](docs/screenshots/docket-conflicting.png)

*Ostrander Precision Manufacturing (fictional): the admin MFA policy drifted to report-only. Prowler counts only enforced policies and fails; Maester still passes. CIS 5.2.2.1 is Conflicting, with both results and their runs. Microsoft TCM recorded the drift too.*

## Notarised evidence (v3)

The ledger is signed by a key on your machine, so on its own it proves only that the key holder wrote it. v3 adds proof that doesn't depend on trusting you:

- **Merkle checkpoints** (RFC 9162): a signed tree head over the whole ledger. One entry is proved with a dozen hashes, and a later checkpoint is proved to extend an earlier one, so nothing was rewritten in between.
- **Independent timestamps** (RFC 3161), opt-in: a timestamp authority you choose signs the checkpoint's hash, so the evidence provably existed by that time. Only the 32-byte hash leaves your machine.
- **Writs that verify themselves:** each entry in an evidence pack carries its proof, other tenants' entries are left out, and `verify.html` checks the whole pack in the auditor's browser with no install and no network. CI checks it agrees with `verify.py`, word for word. [Try it on the sample writ](https://danielguillaumont.github.io/adjudicator/verify/).
- **OSCAL in and out:** every writ carries OSCAL 1.2.3 Assessment Results and a POA&M, validated against NIST's schemas; import any OSCAL catalog or baseline (SP 800-53 Moderate, for example) as a framework, and crosswalks that let evidence count across frameworks, labelled as derived.
- **Evidence request lists:** import the auditor's list, confirm what answers each request, and send back each one marked Provided, Partial or Missing.

![The Requests screen in the fictional demo: an auditor's quarterly request list with each request Provided, Partial or Missing, and the controls and documents that answer it.](docs/screenshots/requests.png)

## Identity governance (v4)

Excommunicado's reviews now start with what matters, from the snapshots it already collects (no new Graph permission):

- **Paths to tier 0:** everyone who holds Global Administrator, Privileged Role or Privileged Authentication Administrator, or a Graph permission as good as one, and everyone who can *obtain* one through nested groups, group or app ownership, or app control, with the shortest route in one sentence.
- **Separation of duties as data:** rules in TOML with a why, sources and framework IDs, and fictional holders that must and mustn't match, checked by `adj sod test`.
- **Workload identities:** every app and service principal rated, with reasons. Whether an app is still used is unknown, never guessed.
- **Risk-ranked reviews:** every item High, Elevated or Routine with its reasons; High first. Measured on a fictional 2,000-identity tenant: 98.8 % precision and 100 % recall against its labels ([what that shows](docs/risk.md)).
- **Review-quality evidence:** pace, bulk use and a possible-rubber-stamp flag per reviewer, from the ledger, in the review's report and the writ.

![The risk-ranked review queue in the fictional demo: a disabled Global Administrator first, marked High risk with each reason and its points, then Elevated items, with review quality below.](docs/screenshots/access-review-queue.png)

*The demo's access review, High risk first: a disabled account still holding Global Administrator. Each reason shows its points; review quality is below. [Paths to tier 0 in the live demo](https://danielguillaumont.github.io/adjudicator/demo/access/tier0/).*

## Your own rules, as evidence (v5)

Scanners decide what they test. v5 lets you state your own rules, holds the Microsoft 365 configuration the scanners only sample, and puts the settings that decide a status under change control:

- **Custom checks as data:** rules in TOML over the latest snapshots, with a fixed set of operators, no code and no network, each with passing and failing cases (`adj checks test`). Results count like a scanner's; unknown is never passing.
- **Conditional Access in plain English:** every policy as a sentence ("Requires multifactor authentication for all users except group Break-glass accounts, for all cloud apps.") and every change between snapshots ("Require MFA for all users: On → Off"), signed in the ledger.
- **Sign-in methods and Secure Score:** which authentication methods are on and for whom, with every change; Microsoft Secure Score kept beyond Microsoft's 90 days, shown as Microsoft's own number, never a percentage.
- **Evidence as code:** mappings, exceptions, freshness windows, checks and separation-of-duties rules as reviewed files in Git. `adj policy plan` and `adj policy sync` apply a commit and ledger it with its author; changes made in the UI since show as drift.
- **Policy documents with review dates:** a policy past its review date makes the controls it supports Stale, with the reason; reminders go to Teams or a webhook.

Three new Graph permissions, each read-only and for its own command: `Policy.Read.All`, `Policy.Read.AuthenticationMethod`, `SecurityEvents.Read.All` ([graph-permissions.md](docs/graph-permissions.md)).

![Conditional Access in the fictional demo: each policy in plain English, and the 1 October change that turned MFA for all users off for three days.](docs/screenshots/conditional-access.png)

*Conditional Access in the demo: each policy as a sentence, and the day "Require MFA for all users" went from On to Off. [Policy repository in the live demo](https://danielguillaumont.github.io/adjudicator/demo/policy/).*

## Excommunicado (access reviews)

Every quarter, auditors ask: "Show me someone checked who has access, and removed what shouldn't be there." Entra's built-in access reviews need P2 or ID Governance licences that many small businesses on Business Premium don't have. Excommunicado does it from Microsoft Graph, read-only, and records every decision in the ledger.

![From the new Global Admin alert to a verified revocation: the alert, the coverage gap, a new privileged-roles review, a revoke decision, the completed review with its revocations pending, the next snapshot verifying them, and the ledger.](docs/excommunicado.gif)

*In the fictional demo: a new Global Admin triggers an alert; a review revokes it; Adjudicator writes the revocation script (it never runs it); the next snapshot verifies the role is gone. The final snapshot (day 95) is generated only for this recording.*

Snapshots, campaigns (access reviews), excommunication (approved revocations), the collector and alerts: see [features](docs/features.md#excommunicado-access-reviews-since-v11).

## Try it in 60 seconds

The quickest look is the [live demo](https://danielguillaumont.github.io/adjudicator/demo/): the real app, read-only, on fictional data. To run it yourself you need Docker:

```powershell
# PowerShell
git clone https://github.com/danielguillaumont/adjudicator.git; cd adjudicator
$env:ADJ_DEMO = "1"; docker compose up --build
```

```bash
# bash
git clone https://github.com/danielguillaumont/adjudicator.git && cd adjudicator
ADJ_DEMO=1 docker compose up --build
```

Open <http://127.0.0.1:3000>. The demo tenant, Harbourline Dental Group (`harbourline.example`), is fictional, with 90 days of Maester and ScubaGear runs. Everything listens on `127.0.0.1` only. Manual setup and real imports: [development](docs/development.md) and [importing](docs/importing.md).

## Security model

1. **Local first:** every service binds to `127.0.0.1`; remote collectors need owner sign-in (Argon2id, CSRF, rate limits).
2. **Tamper-evident:** the ledger is append-only, hash-chained and Ed25519-signed with a key that never leaves your machine.
3. **Redacted by default:** names, emails, object IDs and IPs become stable tokens before storage.
4. **Read-only towards Microsoft 365:** least-privilege Graph, certificates or device code, never client secrets; revocations are a script you run.
5. **Uploads are untrusted:** size and depth limits, safe parsing, mismatched files refused.

More in [features](docs/features.md#security-model-in-full) and the [threat model](docs/threat-model.md).

## Framework licensing

- **Full text:** NIST CSF 2.0 (public domain) and the CISA SCuBA baselines (CC0).
- **IDs and short neutral titles only:** CIS Microsoft 365 Foundations, ISO/IEC 27001:2022 Annex A and SOC 2. Their wording is copyrighted. If you hold a licence, `adj catalog import-text` attaches your own copy locally, and it is never exported.

Details: [frameworks](docs/frameworks.md).

## Measured, not claimed

Counted from the repository at v5.0.0. The [website](https://danielguillaumont.github.io/adjudicator/#measured) recomputes them on every build, linked to the exact commit.

| Number | What | Source |
| --- | --- | --- |
| 1,009 | API tests (pytest), run on SQLite and PostgreSQL in CI | [`apps/api/tests`](apps/api/tests) |
| 67 | end-to-end tests in a real browser, with axe accessibility checks on every screen | [`apps/web/e2e`](apps/web/e2e) |
| 106 | web unit tests | [`apps/web/tests`](apps/web/tests) |
| 21 | collector tests (Pester) on Windows PowerShell 5.1 and PowerShell 7 | [`collectors/tests`](collectors/tests) |
| 513 | framework controls catalogued: NIST CSF 106, SCuBA 109, CIS 144, ISO 27001 93, SOC 2 61 | [`catalogs/`](catalogs) |
| 60 s | to import a year of daily runs for 3 tenants from 3 scanners (3,285 runs); then a checkpoint over all 3,289 entries takes 12 ms, one inclusion proof 9 ms, and verifying the whole ledger 0.8 s (SQLite, 2-CPU runner) | [`docs/benchmarks.md`](docs/benchmarks.md) |
| 1.8 s | to rank a full access review of 6,611 grants on a fictional 2,000-identity tenant; finding its paths to tier 0 takes 0.3 s, and the review screen is ready in about a second (SQLite, 2-CPU runner) | [`docs/benchmarks.md`](docs/benchmarks.md) |
| 91 ms | to verify the sample writ end to end with its own `verify.py`: 42 files, 222 signed ledger entries with Merkle proofs and a timestamped checkpoint (median of 5, 2-CPU runner) | [`docs/sample-writ`](docs/sample-writ/README.md), [`scripts/site/measure.py`](scripts/site/measure.py) |

## Roadmap

- **v4 "Blood Oath"** (released): Excommunicado grows into identity governance.
- **v5 "Rules of the Table"** (released): your own checks as data, Conditional Access and sign-in methods as evidence, and evidence as code.
- **v6 to v10:** trust in the tool itself, an assistant with receipts, integrations, real-tenant field tests, and a public flagship release.

The plan is in [`docs/roadmap/ROADMAP.md`](docs/roadmap/ROADMAP.md); progress is in [`docs/progress.md`](docs/progress.md) and the [changelog](CHANGELOG.md).

## Origins

Adjudicator began as **The Continental**, a career evidence tracker (v0.1 to v0.3). Its releases and tags remain as the origin story, and its documents are in [`docs/archive/continental/`](docs/archive/continental/). The theme stays in the names; every themed term carries a plain label. See the [brand guide](docs/brand/brand.md).

Licensed under [MIT](LICENSE).
