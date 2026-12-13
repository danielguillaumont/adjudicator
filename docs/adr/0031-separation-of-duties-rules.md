# ADR 0031: Separation-of-duties rules as data

- Status: accepted
- Date: 2026-12-13

## Context

v4 plan, W4 and M3. Access reviews showed each grant on its own, so a person holding two grants that are fine alone but toxic together (submit and approve payments; assign roles and control apps) passed review one line at a time. Microsoft Entra ID Governance's separation-of-duties checks stop a user from *requesting* an access package when they already hold an incompatible access package or group ([Microsoft Learn](https://learn.microsoft.com/en-us/entra/id-governance/entitlement-management-access-package-incompatible), checked 2026-12-13); they don't report combinations of directory roles and groups that were assigned directly.

## Decision

- **Rules are TOML files**, not code: built-in rules in `catalogs/sod/` (shipped in the image) and a tenant's own in `<data dir>/sod/` (never committed). Each rule has an ID (`SOD-ENTRA-01`), a plain-English title and why, two or more **sides** (roles by name at directory scope, groups by display name, Microsoft Graph application permissions by value), at least one https **source**, framework references (IDs only: NIST CSF PR.AA-05, SOC 2 CC6.3, ISO 27001 5.3), and an optional **expect** block naming fictional holders in a fixture who must and must not match.
- **Matching** (`sod.py`, pure): a principal matches when it holds at least one item of every side, directly or through nested groups (including roles held by a group). Active and PIM-eligible both count: eligible means the person can activate it. Roles scoped to an administrative unit don't count.
- **`adj sod test`** replays each fixture named in an expect block through the real collector into a throwaway in-memory database and checks the expectations; `adj sod list` lists the loaded rules. A bad rule file is refused with the file, rule and reason.
- **Built-in rules** are deliberately few: assign roles + control apps (SOD-ENTRA-01) and assign roles + run access reviews (SOD-ENTRA-02). Sources: [Microsoft Entra built-in roles](https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/permissions-reference) and [least privileged roles by task](https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/delegate-by-task) (both checked 2026-12-13), and NIST SP 800-53 Rev. 5 AC-5. Business rules (payments, vendors) are tenant-specific; the Pemberton fixture ships two as an example.
- **Where it shows:** `GET /api/identity/snapshots/{id}/sod`, a **Separation of duties** screen, the `sod_conflict` review recommendation on each grant that carries a side (including the outer group of a nested chain), and `identity/sod.json` plus a summary section in writs. Writs also gain `identity/tier0.json` (ADR 0030).

## Consequences

- The Pemberton fixture's planted conflicts match and its decoys (one side only; an allowed combination) don't, checked by `adj sod test` in tests.
- Adding a rule is a reviewed text change with a source, not a code change.
- A tenant rule file with an error stops campaign creation and writ export with a specific message rather than silently skipping the check.
