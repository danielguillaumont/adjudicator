# ADR 0034: Custom checks as data

- Status: accepted
- Date: 2026-12-13

## Context

v5 plan, W1 and M0. Everything Adjudicator judged came from someone else's checks. A tenant's own rule ("two break-glass accounts hold Global Administrator", "no guest holds a directory role") meant writing a Maester custom test in PowerShell (Pester), which arrives as one more scanner row, untested unless its author wrote tests too.

## Decision

- **Checks are TOML**, built in under `catalogs/checks/` and the tenant's own under `<data dir>/checks/`. Each has an ID, title, why, a target (`grants` or `principals` from the latest identity snapshot), `select` conditions, and what must hold: `forbid` (no such record), `require` (every selected record meets these), and/or `min_count`. Control mappings are declared in the check.
- **A fixed operator set, no code.** Conditions are a field name, one of a closed list of operators (`equals`, `in`, `contains`, `matches` as a plain glob, `at_least`, `is_true`, `exists`, …) and a value. There is no expression language, no scripting, no file or network access; field names are plain dotted identifiers.
- **Unknown is unknown.** A record that doesn't know a field (sign-in without the licence, for example) is neither passing nor failing for that condition. A check that can't decide is imported as `skipped` with the reason, so it never counts towards Satisfied.
- **Cases are mandatory.** Every check carries at least one passing and one failing case of fictional records; `adj checks test` runs them all and the suite runs it for the built-in ones. A bad file is refused with the file, check and reason.
- **Results are a run.** `adj checks run` writes an `adjudicator-checks/1` document and imports it through the normal importer as the tool `checks` (migration 0012), so results are ledgered, map to controls, go stale and travel in writs like any scanner's. Check refs are `custom:<ID>`.
- **Mappings:** built-in checks' controls sync with the catalogs as curated mappings. The tenant's own become owner mappings, ledgered as `mapping.decided`, the first time `adj checks run` sees them; an existing mapping, approved or rejected, is left alone.

## Consequences

- Maester custom tests keep working and keep importing; Adjudicator's checks are the declarative complement over its own ledgered data.
- Targets grow with later milestones (Conditional Access policies in M1, the authentication methods policy in M2) without changing the format.
- The closed operator set limits what a check can say. That's deliberate: a reviewer who doesn't program can read every check, and nothing in a check file can run code.
