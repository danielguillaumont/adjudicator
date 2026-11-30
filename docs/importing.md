# Importing ScubaGear and Maester results

Adjudicator doesn't run the tools. You run ScubaGear or Maester as usual, then import the JSON file each one writes.

| Tool | File to import |
| --- | --- |
| ScubaGear | `ScubaResults_<id>.json` in the output folder (`M365BaselineConformance_<date>/`) |
| Maester | `TestResults-<date>.json` written by `Invoke-Maester` (in `test-results/` by default) |

## In the web app

Open **Import results**, choose the tool and the file, and leave the tenant on **Detect from the file**. The tenant is matched by its Microsoft tenant ID; the first import for a tenant creates it.

## From the command line

A path can be a file or a folder; folders are searched recursively for matching files.

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj import scubagear C:\ScubaGear\M365BaselineConformance_2026_09_05_07_02_11
.\.venv\Scripts\adj import maester .\test-results\TestResults-2026-09-05-060411.json
```

```bash
# bash, from apps/api
.venv/bin/adj import scubagear ~/scubagear/M365BaselineConformance_2026_09_05_07_02_11
.venv/bin/adj import maester ./test-results/TestResults-2026-09-05-060411.json
```

Add `--tenant <id>` to import into a specific tenant; a file from a different Microsoft tenant is refused. The exit code is 0 when every file was imported or already present, 1 when any file was refused, and 2 for usage errors.

## Over HTTP

`POST /api/runs` takes a multipart form with `tool` (`scubagear` or `maester`), `file` and an optional `tenantId`. Writes must send `X-Adjudicator-Client` (see `docs/adr/0005-local-api-request-guards.md`):

```bash
curl -H "X-Adjudicator-Client: script" -F tool=maester -F "file=@TestResults-2026-09-05-060411.json" \
  http://127.0.0.1:8400/api/runs
```

```powershell
curl.exe -H "X-Adjudicator-Client: script" -F tool=maester -F "file=@TestResults-2026-09-05-060411.json" `
  http://127.0.0.1:8400/api/runs
```

The response is `201` for a new run and `200` when the same file was already imported. Errors are `413` (over 50 MB), `422` (not the claimed tool's output, with the reason) and `409` (wrong tenant).

## What happens to the file

- **The raw file is kept unchanged**, named by its SHA-256 under `data/artifacts/` and readable by the owner only. It is never shown in the UI and is exported only if you opt in for that export.
- **Importing the same file twice does nothing.** The SHA-256 identifies it, and you get a clear "Already imported" message.
- **Details are redacted before storage.** UPNs and email addresses, object IDs and IP addresses become stable tokens such as `user-3f9a0c1d2e4b`, salted per tenant. The same user always gets the same token, so repeated failures stay visible.
- **Owner overrides are kept with the original.** When ScubaGear marks a policy Omitted or Incorrect result, both the tool's result and the adjusted one are stored. How each tool result maps to an outcome is in `docs/adr/0004-outcome-mapping.md`.
- **Limits:** 50 MB per file, JSON nested at most 64 levels deep, at most 5,000 results per file.

## Demo data

`adj demo seed` shows what it would import; `adj demo seed --apply` imports the fictional Harbourline story (`fixtures/harbourline`). With Docker, start with `ADJ_DEMO=1`.
