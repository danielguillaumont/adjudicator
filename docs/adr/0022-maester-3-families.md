# ADR 0022: Maester 3.0 families, NotRun rows and repeated IDs

- Status: accepted
- Date: 2026-12-13

## Context

Maester 3.0.0 (tag dated 2026-11-30, commit c176c66) changed its result rows. Checked in `powershell/internal/report/ConvertTo-MtMaesterResult.ps1` and `powershell/internal/engine/Get-MtPesterRowAnnotation.ps1` at that tag:

- A test that runs once per object (a **family**, for example MT.1033 "User should be blocked from using legacy authentication", once per user) produces one row per instance. Each row has its own `Id` (`MT.1033.0`, `MT.1033.1`, …), `ParentId` (`MT.1033`) and `InstanceId`. The object, often a user's UPN, is in the row's title.
- Rows can be `NotRun`, with a `ReasonCode` (`NotSelected`, `ExcludedById`, `DryRun`, `DeselectedAtRuntime`, …). Maester's own note: such a row's result "is not reported".
- A skipped row can carry `ReasonCode = NotApplicable`.
- Schema 2.1 adds fields (`Format`, `ReasonDetail`, `Diagnostics`, `Taxonomy`, …) that don't change the meaning of a row.

Adjudicator's parser (`maester-1`) kept one result per `Id` and let the last row win. In 3.0 that makes every instance a separate check that no mapping covers. Worse, Maester 2.x already repeated the same `Id` for every instance, so a failure for one user could be overwritten by a later pass for another: a silent false pass.

Separately, check titles are stored once for all tenants and weren't redacted, so a per-user title could put a UPN into the shared checks table.

## Decision

- Parser **`maester-2`** groups rows by `ParentId` (only when the row's `Id` starts with it) or by repeated `Id`, and gives **one result per test**: the worst outcome of the rows that ran, in the order fail, error, manual, warn, pass, not applicable; skipped only when every row that ran was skipped. The detail names every instance and its outcome (worst first, at most 50), and attributes keep the instance count and outcomes.
- `NotRun` rows never count in a family. A test whose rows are all `NotRun` is `skipped` (no result), under the family's ID.
- `Skipped` with `ReasonCode = NotApplicable` is `not_applicable`.
- A family's title is the part every instance title shares (the per-object tail removed). Every check title is also scrubbed on import: UPNs/emails and GUIDs become `[user]` and `[id]` (IP-like text is kept, because control IDs such as 5.2.2.1 look like addresses). Details stay redacted with the tenant's salt as before.
- Runs imported earlier keep `maester-1` as their parser version; nothing is re-parsed silently. Re-importing an old file creates nothing new (same artifact), so an operator who wants the corrected outcomes for old files can import them into a fresh database.
- A Maester 3.0 contract fixture (`fixtures/contract/maester/v3.0/`, fictional, from `scripts/fixtures/write_maester3_contract.py`) joins the supported-versions table.

## Consequences

- Mappings to a family's ID (MT.1033) keep working across 2.x and 3.0.
- A family with any failing instance fails. Owners see which instances failed in the detail, not as separate checks.
- 2.x imports of tests that repeat IDs can change outcome between `maester-1` and `maester-2` (a hidden failure now shows). The CHANGELOG says so.
