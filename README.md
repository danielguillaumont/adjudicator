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

Adjudicator turns your Maester and ScubaGear runs into a signed, hash-chained evidence history. It maps that history to NIST CSF, CISA SCuBA, CIS, ISO 27001 and SOC 2, and packs it into an evidence pack an auditor can verify offline. **Excommunicado** (access reviews) does Entra access reviews from Microsoft Graph, without an Entra ID P2 licence.

![The PR.AA-03 docket on 2 October 2026 in the fictional demo. MFA has been off since the day before, so the control is Failing, and the attestation recorded on 25 September is marked Stale with the reason.](docs/screenshots/docket-drift.png)

*The fictional demo on 2 October 2026. MFA was switched off the day before, so NIST CSF PR.AA-03 is Failing, and the ruling (attestation) recorded on 25 September is marked Stale, with the reason. [Open it in the live demo](https://danielguillaumont.github.io/adjudicator/demo/dockets/?framework=nist-csf-2&control=PR.AA-03&at=2026-10-02).*

## Why not just Maester or ScubaGear?

Adjudicator runs on top of them; it doesn't replace them.

- **They show today. Auditors ask about the period.** Adjudicator keeps every run and counts days without a run as unknown, never passing.
- **A folder of HTML reports proves nothing.** Every import, decision and export goes into an append-only, signed, hash-chained ledger (evidence history). Edits show up.
- **Checks aren't controls.** Dockets map results to framework controls, each with a named status and its reasons (Satisfied, Partial, Failing, No evidence, Stale, Excepted), not a score.
- **Some things need a human.** Rulings (attestations) sit next to the automated evidence and go stale by themselves when that evidence changes.

## How it works

```mermaid
flowchart LR
  C["Collect<br/>Maester · ScubaGear · Graph"] --> L["Ledger<br/>(evidence history)<br/>signed, hash-chained"]
  L --> D["Dockets<br/>(control and its evidence)<br/>named status, reasons"]
  D --> R["Rulings<br/>(attestations)<br/>and exceptions"]
  R --> W["Writ<br/>(evidence pack)<br/>verify.py, offline"]
```

Every step is appended to the ledger. More detail: [what Adjudicator does](docs/features.md).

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

Counted from the repository at v1.1.1. The [website](https://danielguillaumont.github.io/adjudicator/#measured) recomputes them on every build, linked to the exact commit.

| Number | What | Source |
| --- | --- | --- |
| 545 | API tests (pytest), run on SQLite and PostgreSQL in CI | [`apps/api/tests`](apps/api/tests) |
| 41 | end-to-end tests in a real browser, with axe accessibility checks on every screen | [`apps/web/e2e`](apps/web/e2e) |
| 82 | web unit tests | [`apps/web/tests`](apps/web/tests) |
| 17 | collector tests (Pester) on Windows PowerShell 5.1 | [`collectors/tests`](collectors/tests) |
| 513 | framework controls catalogued: NIST CSF 106, SCuBA 109, CIS 144, ISO 27001 93, SOC 2 61 | [`catalogs/`](catalogs) |
| 378 ms | to verify the sample writ end to end with its own `verify.py`: 28 files, 185 signed ledger entries (median of 5, on a laptop) | [`docs/sample-writ`](docs/sample-writ/README.md), [`scripts/site/measure.py`](scripts/site/measure.py) |

## Roadmap

- **v1.2 "Live":** a read-only MCP server, a lab tenant run end to end with the real tools, and a documentation site.
- **v1.3 "Answer":** security questionnaire answering where every answer cites ledger evidence, or says "Unknown".

The full plan is in [`BUILD_PLAN.md`](BUILD_PLAN.md); progress is in [`docs/progress.md`](docs/progress.md) and the [changelog](CHANGELOG.md).

## Origins

Adjudicator began as **The Continental**, a career evidence tracker (v0.1 to v0.3). Its releases and tags remain as the origin story, and its documents are in [`docs/archive/continental/`](docs/archive/continental/). The theme stays in the names; every themed term carries a plain label. See the [brand guide](docs/brand/brand.md).

Licensed under [MIT](LICENSE).
