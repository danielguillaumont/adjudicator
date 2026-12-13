# ADR 0035: Conditional Access snapshots and plain-English diffs

- Status: accepted
- Date: 2026-12-13

## Context

v5 plan, W2 and M1. Scanners report pass or fail for their own Conditional Access tests, but Adjudicator never held the policies themselves, so it couldn't show what a policy said on a given day or what changed between two days. Community tools keep policy history and diffs (ConditionalAccessIQ) or document policies (idPowerToys); none of them sign the history or tie it to controls.

## Decision

- **Read-only collection** with `adj collect ca`: `GET /identity/conditionalAccess/policies` and `GET /identity/conditionalAccess/namedLocations`, Microsoft Graph v1.0. **`Policy.Read.All`** is the least-privileged permission for both, delegated and application ([List policies](https://learn.microsoft.com/graph/api/conditionalaccessroot-list-policies), [List namedLocations](https://learn.microsoft.com/graph/api/conditionalaccessroot-list-namedlocations), both checked 2026-12-13). It's a separate command with its own permission, like TCM; identity snapshots don't need it. A test pins each collector's permission and that it's documented.
- **Built from the documented schema** (checked 2026-12-13): the policy's `state` (`enabled`, `disabled`, `enabledForReportingButNotEnforced`) ([conditionalAccessPolicy](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccesspolicy?view=graph-rest-1.0)); conditions ([conditionSet](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessconditionset?view=graph-rest-1.0), [users](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessusers?view=graph-rest-1.0), [applications](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessapplications?view=graph-rest-1.0), [locations](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccesslocations?view=graph-rest-1.0), [platforms](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessplatforms?view=graph-rest-1.0)); grant controls with `operator` AND/OR and the built-in controls ([grantControls](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessgrantcontrols?view=graph-rest-1.0)); session controls ([sessionControls](https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccesssessioncontrols?view=graph-rest-1.0), [signInFrequency](https://learn.microsoft.com/en-us/graph/api/resources/signinfrequencysessioncontrol?view=graph-rest-1.0)). **Assumption:** the policy list returns the authentication strength's display name inline; if it doesn't, the policy says "authentication strength" with its ID token instead. A value Microsoft adds later is shown as itself, never dropped.
- **Stored resolved and redacted.** Users become their redacted tokens; groups, roles, apps and named locations become their names (from the latest identity snapshot and the collection); policy IDs and unknown IDs become tokens. The normalised document is a content-addressed artifact; each new snapshot is ledgered (`ca.snapshot`) with the number of changes. A collection identical to the latest (apart from its time) stores nothing.
- **Plain English.** `conditional_access.render` gives one sentence per policy ("Requires multifactor authentication for all users except group Break-glass accounts, for all cloud apps."), and `diff` gives a line per change ("On → Off", "users excluded: added group Reception", "grant: … → …"). Golden tests pin both on the fictional fixture and on every documented condition, control and session type.
- **Checks can target `ca_policies`** (ADR 0034): two built-in checks, an enforced legacy-authentication block and an enforced MFA policy for all users. Report-only and off don't count.
- **Where it shows:** a **Conditional Access** screen (each snapshot, every change), `GET /api/ca`, and `configuration/conditional-access.json` plus a summary section in writs (policies at the end of the period and every change seen within it).

## Consequences

- The demo's story is now visible as configuration, not only as scanner failures: "Require MFA for all users" goes On → Off on 1 October and back on 4 October, and CHK-CA-02 fails on the snapshot in between.
- Granting `Policy.Read.All` is Daniel's step; everything was built and tested on fictional recorded responses.
