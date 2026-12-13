# ADR 0029: Workload identity risk levels

- Status: accepted
- Date: 2026-12-13

## Context

v4 plan, W2 and M1. Service principals were listed in snapshots, but their own risk wasn't assessed, and access reviews treated them like any other principal. Apps are the usual persistence route after a compromise, and Microsoft's own reviews of service principals need Workload ID Premium on top of P2 or ID Governance ([Microsoft training module](https://learn.microsoft.com/en-us/training/modules/manage-security-controls-identity-access/49-configure-role-management-access-reviews-microsoft-entra-id-governance), checked 2026-12-13).

## Decision

- **Pure module** `workload.py` gives every service principal a named level (Critical, High, Medium, Low, None) with the findings that set it. No score.
- **Tier-0-equivalent Graph application permissions** (Critical): `RoleManagement.ReadWrite.Directory` (assign any role), `AppRoleAssignment.ReadWrite.All` (grant itself any permission, bypassing consent), `Application.ReadWrite.All` (add a credential to a more privileged app and act as it) and `Policy.ReadWrite.PermissionGrant` (a grant policy that lets an app receive `RoleManagement.ReadWrite.Directory`). Sources, checked 2026-12-13: [SpecterOps, Azure privilege escalation via API permissions abuse (2021)](https://specterops.io/blog/2021/12/01/azure-privilege-escalation-via-azure-api-permissions-abuse/), [Tenable, dangerous API permissions](https://tenable.com/indicators/ioe/entra/DANGEROUS-API-PERMISSIONS-AFFECTING-THE-TENANT), [Tenable, dangerous delegated permissions](https://tenable.com/indicators/ioe/entra/DANGEROUS-DELEGATED-PERMISSIONS-AFFECTING-THE-TENANT).
- **`Directory.ReadWrite.All` is High, not tier 0**, following [SpecterOps (2024)](https://specterops.io/blog/2024/02/12/directory-readwrite-all-is-not-as-powerful-as-you-might-think/): Microsoft's documentation overstates it. The rest of the existing high-impact list is High too.
- Other findings: high-impact delegated scopes consented for all users (High); a powerful app registered in another organisation's tenant (Medium); application permissions with no owner (Medium, High if powerful); client secrets (Low, Medium if powerful); a credential valid for more than two years (Medium); a credential expiring within 30 days (Low); only expired credentials (Low, Medium if powerful); disabled sign-in (noted).
- **Usage is unknown.** Service principal sign-in activity isn't collected, so Adjudicator never says an app is unused.
- **Data:** the normaliser now keeps each credential's start date and whether the app's owning organisation is this tenant (`homeTenant`). Older snapshots lack both, so long-lived and third-party findings simply don't fire for them. No new Graph permission or request.
- **Where it shows:** `GET /api/identity/snapshots/{id}/workloads`, a **Workload identities** screen in the Excommunicado section, and `identity/workloads.json` plus a summary section in every writ (from the latest snapshot taken by the end of the period).

## Consequences

- The Pemberton fixture's three planted tier-0 apps are the only Critical ones (test), and the decoys (a third-party mail archiver, an intranet search app with `Sites.FullControl.All`) are High.
- Paths through app ownership (an owner of a Critical app can act as it) are M2's job; this ADR rates the apps themselves.
