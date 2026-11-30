# Adjudicator

**Tamper-evident security evidence for Microsoft 365.** Adjudicator turns your Maester and ScubaGear runs into a signed evidence history. It maps that history to NIST CSF, CISA SCuBA, CIS, ISO 27001 and SOC 2, and packs it into an evidence pack an auditor can verify offline. Since v1.1, **Excommunicado** adds access reviews from Microsoft Graph for every Entra tenant, without an Entra ID P2 licence.

![The PR.AA-03 docket on 2 October 2026 in the fictional demo. MFA has been off since the day before, so the control is Failing, and the attestation recorded on 25 September is marked Stale with the reason.](docs/screenshots/docket-drift.png)

*Above: the fictional demo tenant on 2 October 2026. MFA was switched off the day before. NIST CSF PR.AA-03 is now Failing, and the ruling (attestation) a human recorded on 25 September is marked Stale, with the reason.*

## Why not just Maester or ScubaGear?

Adjudicator runs on top of them; it doesn't replace them.

- **They tell you about today. Auditors ask about the whole period.** Adjudicator keeps every run, shows what changed between runs, and counts days without a run as unknown, never as passing.
- **A folder of HTML reports proves nothing.** Every import, ruling and export goes into an append-only ledger (evidence history), and each entry is hash-linked and Ed25519-signed. Edits show up.
- **Checks aren't controls.** Dockets map results to framework controls and give each control a named status with reasons (Satisfied, Partial, Failing, No evidence, Stale, Excepted), not a score.
- **Some things need a human.** Rulings (attestations) and exceptions sit next to the automated evidence, and a ruling goes stale by itself when the evidence under it changes.

## Try it in 60 seconds

You need Docker. The data is fictional: Harbourline Dental Group, `harbourline.example`, with 90 days of Maester and ScubaGear runs.

```powershell
# PowerShell
$env:ADJ_DEMO = "1"; docker compose up --build
```

```bash
# bash
ADJ_DEMO=1 docker compose up --build
```

Open <http://127.0.0.1:3000>. Everything listens on `127.0.0.1` only. Manual setup without Docker is in [`docs/development.md`](docs/development.md).

![A tour of the demo: overview, a docket during the MFA drift, a run diff, the ledger, writs and a writ's report.](docs/demo.gif)

## Excommunicado (access reviews), new in v1.1

> Every quarter, auditors ask the same thing: "Show me someone checked who has access, and removed what shouldn't be there." Entra's built-in access reviews need Entra ID P2 or ID Governance licences that many small businesses on Business Premium (P1) don't have, so they do it in spreadsheets.

Excommunicado does it from Microsoft Graph, records every decision in the ledger, and flags new access granted since the last review.

![From the new Global Admin alert to a verified revocation: the alert, the coverage gap, a new privileged-roles review, a revoke decision, the completed review with its revocations pending, the next snapshot verifying them, and the ledger.](docs/excommunicado.gif)

- **Identity snapshots** (`adj collect identity`): users, guests, roles, groups and app permissions, collected **read-only** with a certificate or device-code sign-in (no client secrets). Data your licence doesn't provide, such as sign-in activity or PIM, shows as **unknown**, never as "never signed in". See [identity](docs/identity.md) and [Graph permissions](docs/graph-permissions.md).
- **Access reviews (campaigns).** Keep or revoke each grant, with deterministic [recommendations](docs/review-rules.md) and offline XLSX sheets for reviewers who never sign in. Grants that appear after a review show as **unreviewed**. A completed review is evidence for PR.AA-05, CC6.2/CC6.3 and A.5.15/A.5.18. See [access reviews](docs/access-reviews.md).
- **Excommunication (approved revocations).** Adjudicator **generates** a reviewed PowerShell script and never changes your tenant by default. It never removes the last Global Admin, never touches break-glass accounts or your own account, and never deletes anyone. The next snapshot **verifies** each revocation. See [remediation](docs/remediation.md).
- **Continuous collection and alerts.** A [collector script](docs/collection.md) for Windows Scheduled Tasks uploads Maester and ScubaGear results with a revocable, upload-only ingest token. [Alerts](docs/alerts.md) go to Teams or a webhook for new privileged access, drift, stale rulings, overdue reviews and expiring app credentials. Payloads are redacted.
- **Coverage over the period.** Each control has a daily timeline: "Satisfied on 84 of 90 days · Failing 3 · Unknown 3". Days without a run are unknown, never passing.

## Also in Adjudicator (since v1.0)

- **Imports.** Upload ScubaGear (`ScubaResults*.json`) or Maester (`TestResults*.json`) output, or use `adj import`. Results are redacted on import: user names, emails, object IDs and IPs become stable tokens. See [importing](docs/importing.md).
- **Runs and drift.** See what changed between any run and the previous one. The overview shows collection gaps and recent drift.
- **Ledger (evidence history).** An append-only, signed, hash-linked record of everything. Check it with `adj ledger verify` or on the Ledger screen. See [ledger](docs/ledger.md).
- **Dockets (a control and its evidence).** Each docket holds:
  - mapped check results and run history;
  - manual evidence files;
  - a status with reasons;
  - a **View as of** date, to see any past day.

  See [statuses](docs/statuses.md).
- **Rulings (attestations) and exceptions.** These are human sign-offs and accepted risks, with expiry dates. A ruling goes stale when its evidence changes or its freshness window ends.
- **Writs (evidence packs).** A signed zip for one framework and period, with a self-contained report and `verify.py` for the auditor. See the [sample writ](docs/sample-writ/README.md) and the [writ docs](docs/writs.md).
- **Frameworks and mappings.** Review suggested check-to-control mappings before they count. See [frameworks](docs/frameworks.md).

Next is v1.2 "Live": a read-only MCP server, and a lab tenant run end to end with the real tools. See [`BUILD_PLAN.md`](BUILD_PLAN.md).

## Framework licensing

Only frameworks whose text may be redistributed ship with full text:

- **Full text:** NIST CSF 2.0 (public domain) and the CISA SCuBA baselines (CC0).
- **IDs and short neutral titles only:** CIS Microsoft 365 Foundations, ISO/IEC 27001:2022 Annex A and SOC 2. Their wording is copyrighted. If you hold a licence, `adj catalog import-text` attaches your own copy locally, and it is never exported.

Details are in [`docs/frameworks.md`](docs/frameworks.md).

## Security model

1. **Local first.** Every service binds to `127.0.0.1`, and writes need a client header. To let collectors on other machines in, turn on owner sign-in first: Argon2id, strict cookies, CSRF tokens, rate-limited. `adj serve` refuses to listen elsewhere without it. Ingest tokens can only upload. See [collection](docs/collection.md).
2. **Tamper-evident.** The ledger is append-only, hash-linked and signed with a key generated locally in `data/keys/` (permissions 0600). The key is never logged or exported; writs carry only the public key.
3. **Redacted by default.** Raw tool output is never shown in the UI and goes into a writ only if you opt in, with a warning.
4. **Uploads are untrusted.** They have size and depth limits, are parsed safely, and are refused when they don't match the tool you chose.
5. **Read-only towards Microsoft 365 by default.** Identity snapshots use read-only Graph permissions. Revocations are a script you review and run yourself. Direct execution is an opt-in CLI feature behind `ADJ_ENABLE_REMEDIATION=1`, with a separate app registration, a dry run and the tenant's domain typed back. Nothing writes to a tenant through the web app, webhooks or ingest.

See the [threat model](docs/threat-model.md).

## Documentation

- [Statuses and how they're computed](docs/statuses.md)
- [Ledger](docs/ledger.md) and [writs](docs/writs.md)
- [Importing results](docs/importing.md) and [frameworks](docs/frameworks.md)
- Excommunicado: [identity snapshots](docs/identity.md), [Graph permissions](docs/graph-permissions.md), [access reviews](docs/access-reviews.md), [review rules](docs/review-rules.md) and [remediation](docs/remediation.md)
- [Continuous collection](docs/collection.md) and [alerts](docs/alerts.md)
- [Development and the local check](docs/development.md)
- [Architecture decisions](docs/adr/) and the [design system](docs/product/design-system.md)
- [Changelog](CHANGELOG.md) and [progress](docs/progress.md)

## Origins

Started as The Continental, a career evidence tracker (v0.1–v0.3). Its releases and tags remain as the project's origin story, and its documents are in [`docs/archive/continental/`](docs/archive/continental/).
