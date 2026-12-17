# Policy repository (evidence as code)

Keep the settings that decide a status in a Git repository, review changes in pull requests, and apply them with a ledgered sync. Design: [ADR 0037](adr/0037-policy-repository.md).

## Start one

PowerShell:

```powershell
adj policy export --repo C:\src\harbourline-policy --tenant harbourline.example
cd C:\src\harbourline-policy
git init; git add -A; git commit -m "Start the policy repository"
adj policy sync --repo C:\src\harbourline-policy
```

bash:

```bash
adj policy export --repo ~/src/harbourline-policy --tenant harbourline.example
cd ~/src/harbourline-policy && git init && git add -A && git commit -m "Start the policy repository"
adj policy sync --repo ~/src/harbourline-policy
```

## What's in it

| File | What it decides |
|---|---|
| `adjudicator-policy.toml` | The schema (`adjudicator-policy/1`) and the tenant's domain. |
| `mappings/<framework>.toml` | Every approved check → control mapping for that framework, each with a one-line rationale. A mapping missing here is rejected on sync. Frameworks without a file aren't touched. |
| `exceptions.toml` | Risk acceptances: `id`, `framework`, `control`, `owner`, `starts`, `expires` (at most 365 days), `justification`. One missing here is ended on sync. |
| `freshness.toml` | Freshness windows that differ from 7 days, as `[framework]` tables of `"CONTROL" = days`. |
| `checks/*.toml` | Your custom checks ([checks.md](checks.md)). |
| `sod/*.toml` | Your separation-of-duties rules. |

Example `exceptions.toml` (fictional):

```toml
[[exception]]
id = "EXC-2026-02"
framework = "cisa-scuba"
control = "MS.AAD.1.1v1"
owner = "IT lead (fictional)"
starts = "2026-11-20T00:00:00Z"
expires = "2027-01-31T00:00:00Z"
justification = "The old practice scanner is replaced in January. Review before expiry."
```

## Plan, sync, drift

- `adj policy plan --repo PATH` lists each change in plain English ("Freshness nist-csf-2 GV.PO-01: 7 → 90 days.") and any problem. Nothing is applied.
- `adj policy sync --repo PATH` applies the repository at its current commit, in one transaction, and adds a `policy.synced` ledger entry with the commit and author. It refuses uncommitted changes.
- `adj policy drift` lists changes made in Adjudicator since the last sync ("added in Adjudicator, not in the repository"). Add `--fail-on-drift` to fail a CI job.

Nothing is deleted by a sync: mappings are rejected, exceptions ended, rule files moved to `<data dir>/<checks|sod>/.removed/`.

## In writs and the app

The **Policy repository** screen shows each sync with its commits and changes, and the drift. Writs carry `configuration/policy-repository.json` and a "Policy repository (change control)" section.
