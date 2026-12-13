# Paths to tier 0

**Paths to tier 0** (Excommunicado → Paths to tier 0) lists everyone who holds a tier-0 role, or can obtain one, from the latest identity snapshot, with the shortest route.

**Tier 0** means Global Administrator, Privileged Role Administrator, Privileged Authentication Administrator (at directory scope, active or eligible through PIM), and Microsoft Graph application permissions that are as good as Global Administrator (see [workloads.md](workloads.md)).

## How someone gets there

| Step | Meaning |
| --- | --- |
| member of | A member of a group that holds, or leads to, a tier-0 role. Nested groups count. |
| owner of | The owner of a role-assignable group can add themselves to it. |
| owns app | The owner of an app can add a credential and act as it. |
| can act as | Application Administrator or Cloud Application Administrator can add a credential to any app, including one with a tier-0 permission. |

Example route: *Noor (redacted) owner of Tier-0 admins; Tier-0 admins: holds Global Administrator (active)*.

## What it doesn't cover

Roles scoped to an administrative unit or one app, Azure resource roles, on-premises paths (such as an Entra Connect server), and credentials stored on machines. Use an attack-path tool such as BloodHound for those.

## Where it's used

- `GET /api/identity/snapshots/{id}/tier0`, or `?format=csv` for a spreadsheet.
- Access reviews: a grant on a path gets the `tier0_path` recommendation (see [review-rules.md](review-rules.md)).

Design and sources: [ADR 0030](adr/0030-paths-to-tier0.md).
