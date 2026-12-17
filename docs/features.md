# What Adjudicator does

A tour of the features, with links to the detail. The [README](../README.md) has the short version; the [live demo](https://danielguillaumont.github.io/adjudicator/demo/) has the real app on fictional data.

## Evidence (since v1.0)

- **Imports.** Upload ScubaGear (`ScubaResults*.json`) or Maester (`TestResults*.json`) output, or use `adj import`. Results are redacted on import: user names, emails, object IDs and IPs become stable tokens. See [importing](importing.md).
- **Runs and drift.** See what changed between any run and the previous one. The overview shows collection gaps and recent drift.
- **Ledger (evidence history).** An append-only, Ed25519-signed, hash-linked record of every import, decision and export. Check it with `adj ledger verify` or on the Ledger screen. See [ledger](ledger.md).
- **Dockets (a control and its evidence).** Each docket holds:
  - mapped check results and run history;
  - manual evidence files;
  - a named status with reasons (Satisfied, Partial, Failing, No evidence, Stale, Excepted);
  - a **View as of** date, to see any past day;
  - a daily timeline over the period: "Satisfied on 84 of 90 days · Failing 3 · Unknown 3". Days without a run are unknown, never passing.

  See [statuses](statuses.md).
- **Rulings (attestations) and exceptions.** Human sign-offs and accepted risks, with expiry dates. A ruling goes stale by itself when its evidence changes or its freshness window ends.
- **Writs (evidence packs).** A signed zip for one framework and period: a self-contained report, the coverage table, the signed ledger entries behind it and `verify.py` for the auditor. See the [sample writ](sample-writ/README.md) and the [writ docs](writs.md).
- **Frameworks and mappings.** NIST CSF 2.0, CISA SCuBA, CIS Microsoft 365, ISO/IEC 27001:2022 Annex A and SOC 2. Suggested check-to-control mappings are reviewed before they count. See [frameworks](frameworks.md).

## Many tenants, many witnesses (since v2.0)

- **More sources:** Prowler's Microsoft 365 results (JSON-OCSF, with its CIS 7.0 mappings), Maester multi-tenant reports (one run per tenant from one file), and a supported-versions table checked by tests ([importing.md](importing.md)). Prowler and TCM are optional: their checks count only for tenants that use them.
- **Microsoft TCM collector:** `adj collect tcm` reads Tenant Configuration Management monitors, baselines and drifts, read-only. Every drift is kept after Microsoft deletes it, with opened, fixed, gone and baseline-changed entries in the ledger, and a **Drift** page ([tcm.md](tcm.md)).
- **Portfolio:** every tenant on one screen, sorted by what needs attention, and a tenant switcher that scopes every screen. Tenant isolation is tested on every tenant-scoped read ([ADR 0020](adr/0020-portfolio-and-tenant-scope.md)).
- **Witness agreement:** when two tools test the same setting and their fresh results disagree, the control is **Conflicting**, with both results and their runs. A Witnesses panel on every docket and a **Disagreements** screen with CSV ([statuses.md](statuses.md), [ADR 0021](adr/0021-witness-agreement.md)).
- **Benchmarked:** a year of daily runs for three tenants from three scanners imports in under a minute ([benchmarks.md](benchmarks.md)).

## Notarised evidence (since v3.0)

- **Merkle checkpoints** (RFC 9162) over the ledger: prove one entry with a short inclusion proof, and prove a later checkpoint extends an earlier one. See [ledger.md](ledger.md).
- **Independent RFC 3161 timestamps**, opt-in, from a TSA you choose; only a 32-byte hash is sent. See [timestamps.md](timestamps.md).
- **Writs that verify themselves** (`adjudicator-writ/2`): every entry carries its proof, other tenants' entries are left out, and `verify.html` checks the pack in a browser. See [writs.md](writs.md).
- **OSCAL out:** Assessment Results and a POA&M in every writ, validated against NIST's schemas. **OSCAL in:** any catalog or baseline as a framework, and crosswalks that derive mappings across frameworks. See [oscal.md](oscal.md).
- **Evidence request lists:** import an auditor's list and answer each request Provided, Partial or Missing from the ledger. See [requests.md](requests.md).

## Excommunicado: access reviews (since v1.1)

- **Identity snapshots** (`adj collect identity`): users, guests, roles, groups and app permissions, collected **read-only** with a certificate or device-code sign-in (no client secrets). Data your licence doesn't provide, such as sign-in activity or PIM, shows as **unknown**, never as "never signed in". See [identity](identity.md) and [Graph permissions](graph-permissions.md).
- **Access reviews (campaigns).** Keep or revoke each grant (K / R / N), with a justification wherever it matters and deterministic [recommendations](review-rules.md), each explained in one sentence. Offline XLSX sheets for reviewers who never sign in, with tampered rows refused. Grants that appear after a review show as **unreviewed**. A completed review is evidence for NIST CSF PR.AA-05, SOC 2 CC6.2/CC6.3 and ISO 27001 A.5.15/A.5.18. See [access reviews](access-reviews.md).
- **Excommunication (approved revocations).** Adjudicator **generates** a reviewed PowerShell script (with `-WhatIf`) and never changes your tenant by default. Guardrails in code: it never removes the last Global Admin, never touches break-glass accounts or your own account, never deletes anyone, and stops at the first unexpected error. The next snapshot **verifies** each revocation. Direct execution is an opt-in CLI feature with a separate app registration, a dry run and the tenant's domain typed back. See [remediation](remediation.md).
- **Continuous collection and alerts.** A [collector script](collection.md) for Windows Scheduled Tasks uploads Maester, ScubaGear and (since v2) Prowler results with a revocable, upload-only ingest token. [Alerts](alerts.md) go to Microsoft Teams or a webhook for new privileged access, drift, stale rulings, overdue reviews and expiring app credentials. Payloads are redacted.

## Identity governance (since v4.0)

- **Paths to tier 0.** Everyone who holds Global Administrator, Privileged Role or Privileged Authentication Administrator (directory scope, active or eligible), or a Graph application permission as good as one, and everyone who can obtain one through nested groups, ownership of a role-assignable group, owning an app, or controlling apps as an Application or Cloud Application Administrator. The shortest route for each, JSON and CSV. See [tier 0](tier0.md).
- **Separation of duties as data.** TOML rules with a why, sources, framework IDs and an `expect` block checked by `adj sod test`; built-in Entra rules plus your own in the data folder. Matches appear on their own screen, on both grants in a review, and in writs. See [separation of duties](sod.md).
- **Workload identities.** Every app and service principal gets a named level with reasons; usage is unknown, never guessed. See [workloads](workloads.md).
- **Risk-ranked reviews.** Every item High, Elevated or Routine with each reason and its points, High first; precision and recall measured on a labelled 2,000-identity fixture. See [risk](risk.md).
- **Review-quality evidence.** Pace, bulk use, named flags and a possible-rubber-stamp flag per reviewer from the ledger; keep streaks; delegation and reminders, ledgered. In the review's report and every writ. See [review quality](review-quality.md).

## Your own rules, as evidence (since v5.0)

- **Custom checks as data.** TOML rules over identity grants and principals, Conditional Access policies and sign-in methods, with a fixed set of operators, no code and no network; each check carries passing and failing cases run by `adj checks test`. Results import as a run and map to controls. See [checks](checks.md).
- **Conditional Access snapshots.** Every policy in plain English and every change between snapshots, collected read-only (`Policy.Read.All`), stored redacted and ledgered. See [Conditional Access](conditional-access.md).
- **Sign-in methods and Secure Score.** The authentication methods policy with its changes (`Policy.Read.AuthenticationMethod`), and Microsoft Secure Score kept day by day beyond Microsoft's 90 days (`SecurityEvents.Read.All`), shown as Microsoft's number. See [posture](posture.md).
- **Evidence as code.** Mappings, exceptions, freshness windows, checks and separation-of-duties rules in a reviewed Git repository; `adj policy plan|sync|drift`, each sync ledgered with its commit and author; writs carry the commit history. See [policy repository](policy-repository.md).
- **Policy documents.** Owners, versions and review cadences; overdue documents make their controls Stale; reviews are ledgered; reminders through alert channels. See [documents](documents.md).

## Security model in full

1. **Local first.** Every service binds to `127.0.0.1`, and writes need a client header. To let collectors on other machines in, turn on owner sign-in first: Argon2id, strict cookies, CSRF tokens, rate-limited. `adj serve` refuses to listen elsewhere without it. Ingest tokens can only upload. See [collection](collection.md).
2. **Tamper-evident.** The ledger is append-only, hash-linked and signed with a key generated locally in `data/keys/` (permissions 0600). The key is never logged or exported; writs carry only the public key.
3. **Redacted by default.** Raw tool output is never shown in the UI and goes into a writ only if you opt in, with a warning.
4. **Uploads are untrusted.** They have size and depth limits, are parsed safely, and are refused when they don't match the tool you chose.
5. **Read-only towards Microsoft 365 by default.** Identity snapshots use read-only Graph permissions. Revocations are a script you review and run yourself. Nothing writes to a tenant through the web app, webhooks or ingest.

See the [threat model](threat-model.md).

## More

- [Development and the local check](development.md), [the brand guide](brand/brand.md) and [the design system](product/design-system.md)
- [Architecture decisions](adr/) and [progress](progress.md)
- [Changelog](../CHANGELOG.md)
