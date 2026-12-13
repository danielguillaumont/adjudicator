# ADR 0030: Paths to tier 0

- Status: accepted
- Date: 2026-12-13

## Context

v4 plan, W1 and M2. Reviews listed who *holds* Global Administrator, but not who can *obtain* it through ownership of a role-assignable group, control of an app with a tier-0 Graph permission, or nested membership. Attack-path tools such as BloodHound CE do this as an attacker's graph across Azure and on-premises; Adjudicator needs a smaller, deterministic answer that a reviewer and an auditor can read.

## Decision

- **Pure module** `tier0_paths.py` builds a directed graph from one snapshot and walks it backwards from tier-0 targets (breadth-first), keeping the **shortest** route per principal. Deterministic: ties are broken by key, and the output is sorted.
- **Tier-0 targets:** a principal holding Global Administrator, Privileged Role Administrator or Privileged Authentication Administrator at directory scope (`/`), active or PIM-eligible; and a service principal holding a tier-0-equivalent Microsoft Graph application permission (ADR 0029).
- **Edges** (who can become what):
  - *member of*: a member of a group that is itself on a path, including nested groups.
  - *owner of*: the owner of a role-assignable group decides who's in it, so indirectly who gets the role ([Microsoft Entra best practices](https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/best-practices), checked 2026-12-13).
  - *owns app*: an app owner can manage its credentials and act as it, which can be an elevation of privilege ([Microsoft Learn, app management roles](https://learn.microsoft.com/en-us/training/modules/plan-design-integration-of-enterprise-apps-for-sso/5-design-implement-app-management-roles), checked 2026-12-13).
  - *can act as*: Application Administrator and Cloud Application Administrator can add credentials to any app and impersonate it ([Microsoft Learn, built-in roles](https://learn.microsoft.com/en-us/training/modules/manage-authorization-microsoft-entra-id/7-microsoft-entra-built-in-roles); [Delegate app registration permissions](https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/delegate-app-roles), checked 2026-12-13). Only edges to apps that are tier-0 targets are kept, so this doesn't flag every app admin.
- **Out of scope:** roles scoped to an administrative unit or a single app (ignored, not tier 0), Azure resource roles, on-premises paths (Entra Connect servers), and credentials that exist on a machine. The screen says so in one line.
- **Reviews:** a grant to a tier-0 role (directory scope), a tier-0-equivalent permission, or a group on a path gets the `tier0_path` recommendation ("This grant is on a path to Global Administrator: …"), suggestion *Review*.
- **Where it shows:** `GET /api/identity/snapshots/{id}/tier0` (JSON, or `?format=csv`) and a **Paths to tier 0** screen in the Excommunicado section.

## Consequences

- The Pemberton fixture's 16 planted tier-0 holders are found exactly, and every decoy is absent (test). Hand-built tests cover nested groups, cycles, scoped roles and app control.
- People's names stay redacted tokens in the output, like elsewhere; groups and apps keep their names.
- No new Graph permission or request: everything comes from data the snapshot already holds.
