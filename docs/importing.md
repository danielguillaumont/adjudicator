# Importing ScubaGear, Maester and Prowler results

Adjudicator doesn't run the tools. You run ScubaGear, Maester or Prowler as usual, then import the JSON file each one writes.

| Tool | File to import |
| --- | --- |
| ScubaGear | `ScubaResults_<id>.json` in the output folder (`M365BaselineConformance_<date>/`) |
| Maester | `TestResults-<date>.json` written by `Invoke-Maester` (in `test-results/` by default) |
| Prowler | `prowler-output-<...>.ocsf.json` written by `prowler m365 -M json-ocsf` (in `output/`) |

## Supported versions

These are the versions the parser contract tests cover (`fixtures/contract/`). Other versions usually work; a file the parser can't read is refused with the reason, never guessed at.

<!-- supported-versions:start -->
| Tool | Version tested | File | Parser |
| --- | --- | --- | --- |
| Maester | 1.3.0 | results file | `maester-2` |
| Maester | 2.1.0 | multi-tenant report (Merge-MtMaesterResult), 2 tenants | `maester-2` |
| Maester | 2.1.0 | results file | `maester-2` |
| Maester | 3.0.0 | results file | `maester-2` |
| ScubaGear | 2.0.0 | results file | `scubagear-1` |
| Prowler | 5.56.0 | results file | `prowler-ocsf-1` |
<!-- supported-versions:end -->

## In the web app

Open **Import results**, choose the tool and the file, and leave the tenant on **Detect from the file**. The tenant is matched by its Microsoft tenant ID; the first import for a tenant creates it.

## From the command line

A path can be a file or a folder; folders are searched recursively for matching files.

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj import scubagear C:\ScubaGear\M365BaselineConformance_2026_09_05_07_02_11
.\.venv\Scripts\adj import maester .\test-results\TestResults-2026-09-05-060411.json
.\.venv\Scripts\adj import prowler .\output
```

```bash
# bash, from apps/api
.venv/bin/adj import scubagear ~/scubagear/M365BaselineConformance_2026_09_05_07_02_11
.venv/bin/adj import maester ./test-results/TestResults-2026-09-05-060411.json
.venv/bin/adj import prowler ./output
```

Add `--tenant <id>` to import into a specific tenant; a file from a different Microsoft tenant is refused. The exit code is 0 when every file was imported or already present, 1 when any file was refused, and 2 for usage errors.

## Over HTTP

`POST /api/runs` takes a multipart form with `tool` (`scubagear`, `maester` or `prowler`), `file` and an optional `tenantId`. Writes must send `X-Adjudicator-Client` (see `docs/adr/0005-local-api-request-guards.md`):

```bash
curl -H "X-Adjudicator-Client: script" -F tool=maester -F "file=@TestResults-2026-09-05-060411.json" \
  http://127.0.0.1:8400/api/runs
```

```powershell
curl.exe -H "X-Adjudicator-Client: script" -F tool=maester -F "file=@TestResults-2026-09-05-060411.json" `
  http://127.0.0.1:8400/api/runs
```

The response is `201` for a new run and `200` when the same file was already imported. Errors are `413` (over 50 MB), `422` (not the claimed tool's output, with the reason) and `409` (wrong tenant).

## Maester multi-tenant reports

A report from `Merge-MtMaesterResult` (Maester 2.1+) holds results for several tenants. Importing it creates **one run per tenant**, matched by each tenant's ID, from a single stored file (`docs/adr/0018-multi-tenant-reports.md`). If you choose a tenant when uploading, or upload with an ingest token, only that tenant's run is imported. A report where a tenant has no ID, or the same tenant appears twice, is refused.

## Maester 3.0 families

Maester 3.0 reports a test that runs once per object (for example MT.1033, once per user) as one row per instance (`MT.1033.0`, `MT.1033.1`, …). Adjudicator rolls them up into **one result for MT.1033**: failing if any instance failed, with every instance and its outcome in the detail. Rows Maester marks `NotRun` (not selected) don't count, and a skip with reason `NotApplicable` counts as not applicable. Maester 2.x repeated the same ID per instance; those rows are rolled up the same way. See [ADR 0022](adr/0022-maester-3-families.md).

## Prowler

Prowler writes one finding per check **per resource** (one per admin account, per group, per policy). Adjudicator stores one result per check, so findings are rolled up (`docs/adr/0017-prowler-import.md`):

- any unmuted **FAIL** makes the check fail; otherwise any **MANUAL** makes it manual; otherwise it passes;
- the result says how many resources were checked ("Prowler checked 12 resources: 2 fail, 10 pass") and keeps up to five failing details;
- a check whose findings are all **muted** in Prowler is stored as skipped with the owner's override (`omitted`) and the original result, like ScubaGear's Omitted, so muting never turns a failure into a pass;
- Prowler's own CIS Microsoft 365 7.0 mappings become curated mappings to the CIS catalog (`catalogs/mappings/prowler-cis-m365.yaml`, IDs only).

Only Prowler's Microsoft 365 provider is accepted; output from other providers is refused by name. Supported: Prowler 5.x JSON-OCSF (contract fixture: `fixtures/contract/prowler/v5.56/`).

## What happens to the file

- **The raw file is kept unchanged**, named by its SHA-256 under `data/artifacts/` and readable by the owner only. It is never shown in the UI and is exported only if you opt in for that export.
- **Importing the same file twice does nothing.** The SHA-256 identifies it, and you get a clear "Already imported" message.
- **Details are redacted before storage.** UPNs and email addresses, object IDs and IP addresses become stable tokens such as `user-3f9a0c1d2e4b`, salted per tenant. The same user always gets the same token, so repeated failures stay visible.
- **Owner overrides are kept with the original.** When ScubaGear marks a policy Omitted or Incorrect result, both the tool's result and the adjusted one are stored. How each tool result maps to an outcome is in `docs/adr/0004-outcome-mapping.md`.
- **Limits:** 50 MB per file, JSON nested at most 64 levels deep, at most 5,000 results (checks) per file, and at most 200,000 Prowler findings.

## Demo data

`adj demo seed` shows what it would import; `adj demo seed --apply` imports the fictional Harbourline story (`fixtures/harbourline`). With Docker, start with `ADJ_DEMO=1`.
