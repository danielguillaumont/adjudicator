# ADR 0004: Mapping tool results to outcomes

- Status: accepted
- Date: 2026-11-30

## Context

ScubaGear and Maester each have their own result vocabulary. Adjudicator stores one outcome per check result (`pass`, `fail`, `warn`, `manual`, `skipped`, `error`, `not_applicable`), and control status (`docs/statuses.md`) is computed from those outcomes. Some tool values have no obvious equivalent, and ScubaGear lets the tenant owner override a result.

## Decision

**Maester** (`Tests[].Result`):

| Maester | Outcome | Why |
| --- | --- | --- |
| Passed | pass | |
| Failed | fail | |
| Skipped, NotRun | skipped | The test didn't evaluate the tenant (licence missing, not selected). Treated as no result, never as passing. |
| Error | error | |
| Investigate | manual | Maester found something a person must judge; it is neither a pass nor a fail. |
| Info | not_applicable | Informational tests make no pass/fail claim, so they must not make a control Partial. |
| anything else | error | An unknown value is surfaced, not guessed. |

**ScubaGear** (`Results.*[].Controls[].Result`):

| ScubaGear | Outcome | Why |
| --- | --- | --- |
| Pass | pass | |
| Fail | fail | |
| Warning | warn | "Should" policies that aren't met. |
| N/A | manual | ScubaGear counts these as "Manual": not implemented in the tool, or a third-party check. Someone must check them by hand. |
| Error, Error - Test results missing, other values | error | |
| `-` | skipped | A policy removed from the baseline. |
| Omitted | skipped, plus `original_outcome` from `OmittedEvaluationResult` and `override = omitted` | The owner chose not to evaluate it (ScubaGear config `OmitPolicy`). |
| Incorrect result | manual, plus `original_outcome` from `IncorrectResult` and `override = incorrect` | The owner says the tool is wrong (`AnnotatePolicy` with `IncorrectResult`); a person must confirm. |

Both the tool's result and the owner's adjustment are kept. The owner's comments are stored, redacted, as the override note, and the UI shows both. An override never turns a failure into a pass: Omitted becomes `skipped` and Incorrect becomes `manual`, so the control stays Partial until a Ruling or Exception covers it.

Check references are namespaced by tool (`maester:MT.1007`, `scuba:MS.AAD.3.2v2`). Parsers carry a version (`maester-1`, `scubagear-1`) that is stored on every run, so later mapping changes can be told apart.

## Consequences

- An owner override can never make a control look Satisfied on its own.
- Changing a mapping means a new parser version; existing runs keep the version they were parsed with and can be re-parsed from their stored artifact.
