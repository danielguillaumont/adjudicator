# ADR 0037: Evidence as code (a reviewed policy repository)

- Status: accepted
- Date: 2026-12-17

## Context

v5 plan, W4 and M3. The configuration that decides a status (which checks count for which control, risk acceptances, freshness windows, custom checks and separation-of-duties rules) lived in the database and was changed in the UI. Each change was ledgered, but nothing was reviewed before it happened. Auditors ask for change-management evidence (who proposed, who approved, when), and teams already produce it with pull requests.

## Decision

- **A policy repository is a folder of TOML files**, normally a Git clone: `adjudicator-policy.toml` (schema `adjudicator-policy/1`, the tenant's domain), `mappings/<framework>.toml`, `exceptions.toml`, `freshness.toml`, `checks/*.toml` and `sod/*.toml`. The last two use the existing formats (ADR 0034, ADR 0031). Unknown keys are refused, so a typo can't silently do nothing.
- **`adj policy export`** writes Adjudicator's current state as a starting point. **`adj policy plan`** shows each change in plain English and any problem (an unknown control, a check never imported, a mapping without a rationale, a failing check case) without applying anything. **`adj policy sync`** applies the repository in one database transaction and ledgers a `policy.synced` entry with the commit, its author, the number of commits since the previous sync and the hash of a stored record (the applied state, the commits and the changes). **`adj policy drift`** (with `--fail-on-drift` for CI) shows changes made in Adjudicator since the last sync.
- **The commit must describe what was applied:** a sync refuses a working tree with uncommitted changes. Git is read with fixed arguments (`rev-parse`, `status`, `log`, `merge-base`), never written, never over the network.
- **Scope of a sync.** Mappings are managed per framework: a framework is managed when its file exists. Derived mappings (crosswalks, ADR 0027) aren't policy; they're recalculated after a sync. Exceptions, freshness windows and rule files are managed in full. Exceptions that have already expired are ignored with a note.
- **Nothing is deleted.** A mapping missing from the repository is *rejected*, an exception missing from it is *ended* (its expiry becomes now, ledgered as `exception.ended`), and a rule file missing from it is moved to `<data dir>/<checks|sod>/.removed/`. An exception made in the UI gets a stable id (`UI-` and 8 hex characters) so it can be exported and adopted.
- **Drift needs no repository:** each sync stores what it applied, so the API and writs compare the database with it. An exception that expires after the sync isn't drift.
- **Authors, not emails.** Commit author names travel with the evidence (that's the point of change control); emails aren't kept.
- **Writs** carry `configuration/policy-repository.json` (each sync in the period with its commits and changes, and drift at export) and a summary section.
- **Round trip:** the files Adjudicator writes are canonical, so a repository that was exported, synced and exported again is byte for byte the same (tested).

## Consequences

- Change control comes with the evidence: an auditor sees which reviewed commit set an exception or widened a freshness window.
- The UI still works; its changes show as drift until the repository catches up (export again, or revert in the UI).
- No Microsoft or Azure step: it works on any local Git clone.
