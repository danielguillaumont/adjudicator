# ADR 0018: Importing Maester multi-tenant reports

- Status: accepted
- Date: 2026-12-12

## Context

Since Maester 2.1, `Merge-MtMaesterResult` combines results from several tenants into one file for a single HTML report with a tenant selector. The shape (from `powershell/public/report/Merge-MtMaesterResult.ps1`, checked 2026-12-12) is:

```json
{ "Tenants": [ <Maester result>, <Maester result>, ... ], "CurrentVersion": "...", "LatestVersion": "...", "EndOfJson": "EndOfJson" }
```

Each element is an ordinary Maester result with its own `TenantId` and `ExecutedAt`. Maester does not de-duplicate: the same tenant may appear more than once. MSPs are among Adjudicator's likeliest users and are exactly who builds these reports.

## Decision

- `parse_runs_for_tool` returns one run per tenant for a merged report, and one run otherwise. `import_runs` imports them all from one upload; `import_run` stays for callers that expect one run.
- **The file is stored once.** Every tenant's run points at the same artifact. Runs are unique per (tenant, artifact), so no schema change is needed, and importing the file again is a no-op per tenant.
- **Every tenant must be identifiable.** A merged report in which a tenant has no `TenantId`, or the same tenant appears twice, is refused with the reason. Import that tenant's own results file instead.
- **A chosen tenant takes only its run.** When the upload names a tenant, or comes through an ingest token (which is scoped to one tenant), only that tenant's run is imported and the response says how many other tenants were skipped. If the report doesn't include that tenant, it's refused. An ingest token can never create runs for other tenants.
- A merged report containing a single tenant is accepted by the ordinary single-run path too.
- `docs/importing.md` carries a supported-versions table generated from the contract fixtures, and a test fails when it drifts.

## Consequences

- The upload response gains `runs` (every run from the file); `run` stays the first, for existing clients.
- The ledger records one `run.imported` entry per tenant, each with the shared artifact hash.
