# Remediation: Excommunication (approved revocations)

When an [access review](access-reviews.md) is completed, every **revoke** decision becomes a revocation to carry out. Adjudicator calls this **Excommunication (approved revocations)**.

**By default, Adjudicator never changes your tenant.** It writes a PowerShell script, you read it and run it, and the next identity snapshot shows whether each revocation took effect. Direct execution exists, but it is off unless you turn it on, and then it runs only from the command line.

## 1. Plan

Completing a review plans one revocation per revoke decision, against the **latest** identity snapshot. The plan is ledgered as `remediation.planned`. Every time a script is downloaded or a dry run is made, the plan is checked again against the newest snapshot and settings. A new break-glass account, for example, blocks its revocation from then on.

Each revocation removes exactly the access that was reviewed, never the account:

| Access | What the revocation does | Graph request | PowerShell (Microsoft Graph SDK) |
| --- | --- | --- | --- |
| Active role | Removes the role assignment | `DELETE /roleManagement/directory/roleAssignments/{id}` | `Remove-MgRoleManagementDirectoryRoleAssignment` |
| Eligible role (PIM) | Asks PIM to remove the eligibility (`adminRemove`) | `POST /roleManagement/directory/roleEligibilityScheduleRequests` | `New-MgRoleManagementDirectoryRoleEligibilityScheduleRequest` |
| Group member | Removes the membership, by reference | `DELETE /groups/{id}/members/{id}/$ref` | `Remove-MgGroupMemberDirectoryObjectByRef` |
| Group owner | Removes the ownership, by reference | `DELETE /groups/{id}/owners/{id}/$ref` | `Remove-MgGroupOwnerDirectoryObjectByRef` |
| App permission | Removes the app role assignment | `DELETE /servicePrincipals/{api}/appRoleAssignedTo/{id}` | `Remove-MgServicePrincipalAppRoleAssignedTo` |
| Delegated permission | Removes the scope from the app's grant, or the whole grant when no scope is left | `PATCH` or `DELETE /oauth2PermissionGrants/{id}` | `Update-MgOauth2PermissionGrant`, `Remove-MgOauth2PermissionGrant` |

A guest whose memberships are revoked loses them, but the guest account stays. Deleting or disabling accounts is out of scope; do that in Microsoft Entra if you decide to.

## 2. Guardrails

These apply to the plan, the script and direct execution. Each one is enforced in code and covered by tests (`apps/api/tests/test_remediation*.py`).

| Guardrail | What happens |
| --- | --- |
| Never remove the last enabled Global Administrator | If the revocations together would leave no enabled Global Administrator (directly or through a role-assignable group), every one of them that removes the role is blocked: "Removing this would leave no enabled Global Administrator, so it isn't done." The script and direct execution also count Global Administrators **live** before changing anything. |
| Never touch break-glass accounts | Accounts on the tenant's break-glass list ([review settings](access-reviews.md#settings)) are blocked: "Break-glass account: Adjudicator never changes it." |
| Never act on the operator's own account | The script looks up who signed in (`/me`) and skips that account. Direct execution reads the operator from the access token and blocks it in the plan: "This is the account running the remediation: Adjudicator never changes its own access." |
| Never delete users | Only the six kinds of request above are possible. Every request is checked against an allow-list before it is sent, so nothing can delete or disable a user, group or app, and memberships are always removed by reference. |
| Stop at the first unexpected error | The batch stops, and the output says what was done, what failed and what wasn't attempted. "Not found" means the access is already gone and counts as done. |

A blocked revocation stays in the list with its reason, and is left out of the script.

## 3. Carry it out: the script (default)

**In the app:** open the completed review. Under **Excommunication (approved revocations)**, tick that you understand the script contains real object IDs, then **Download revocation script (.ps1)**.

**From the command line:**

```powershell
adj remediate plan "Autumn access review"     # what would be revoked, with guardrails applied
adj remediate script "Autumn access review"   # writes excommunication-autumn-access-review.ps1
```

The commands are the same in bash.

The download is ledgered (`remediation.script_generated`) with the script's SHA-256. The script itself is not stored: it holds real object IDs so that it can run, so keep it private and delete it when you're done.

Run it in Windows PowerShell 5.1 or PowerShell 7, with the Microsoft Graph PowerShell SDK installed. The script's header names the exact scopes it needs:

```powershell
Connect-MgGraph -TenantId <tenant ID> -Scopes <scopes from the script header>
.\excommunication-autumn-access-review.ps1 -WhatIf   # shows what it would do, changes nothing
.\excommunication-autumn-access-review.ps1
```

Before changing anything, the script checks that you are signed in to the right tenant, as yourself (delegated). If the plan removes a Global Administrator, it also checks that another one remains. It has one commented block per revoke decision: who decided, when and why, and the single command that carries it out.

## 4. Verify

Take a new identity snapshot afterwards (`adj collect identity`). Each new snapshot settles the open revocations:

| Shown as | Meaning |
| --- | --- |
| **Revoked (pending verification)** | Planned, or carried out by Adjudicator, and no snapshot has been taken since. |
| **Revoked (verified)** | A snapshot taken after the review (or after execution) no longer shows the access. Ledgered as `remediation.verified`. |
| **Revocation not observed** | A later snapshot still shows the access. Run the script, or remove the access in Microsoft Entra. Ledgered as `remediation.not_observed`. |
| **Blocked** | A guardrail stops Adjudicator from changing it. The reason is shown. |
| **Failed** | Direct execution got an unexpected error. The error is shown, with names and IDs redacted. |

A snapshot older than the review says nothing about it. `adj remediate verify "<review>"` re-checks against the latest snapshot.

In the fictional demo, the "Autumn access review" revokes 8 grants. The referrals guest left the group on day 75, so the day-88 snapshot shows that one as **Revoked (verified)**. The other 7 are **Revocation not observed**, because nobody has run the script yet.

## 5. Direct execution (optional, off by default)

Use it only if you want Adjudicator itself to send the requests. It needs all of these:

1. `ADJ_ENABLE_REMEDIATION=1`.
2. A **separate** app registration with write permissions ([graph-permissions.md](graph-permissions.md#the-remediation-app-optional-what-it-needs-and-why)), with a certificate or device-code sign-in. It is never the read-only snapshot app, and client secrets are not supported.
3. A **dry run** of the same plan within the last 24 hours. It checks everything and changes nothing:
   - the tenant in the token;
   - the permissions the plan needs;
   - who the operator is;
   - how many Global Administrators remain.

   The dry run is ledgered with the plan's hash. If anything changes afterwards (a new snapshot, a setting or a decision), run it again.
4. The tenant's **primary domain**, typed back.

PowerShell:

```powershell
$env:ADJ_ENABLE_REMEDIATION = "1"
adj remediate dry-run "Autumn access review"
adj remediate execute "Autumn access review" --confirm-domain harbourline.example
```

bash:

```bash
export ADJ_ENABLE_REMEDIATION=1
adj remediate dry-run "Autumn access review"
adj remediate execute "Autumn access review" --confirm-domain harbourline.example
```

Requests go one at a time, and throttling is retried. Each outcome is ledgered: `remediation.executed`, or `remediation.failed` followed by a stop. Direct execution is not available from the browser, the API, the MCP server, webhooks or the ingest API. It is tested only against mocked Microsoft Graph.

## Ledger entries

| Entry | When |
| --- | --- |
| `remediation.planned` | A review is completed, or a later plan changes a revocation (for example, it becomes blocked) |
| `remediation.script_generated` | A script is downloaded (its SHA-256, and how many revocations it holds) |
| `remediation.dry_run` | A dry run (plan hash, operator token, problems found) |
| `remediation.executed` / `remediation.failed` | Direct execution of one revocation |
| `remediation.verified` / `remediation.not_observed` | A new snapshot settles a revocation |

Payloads carry tokens and redacted names only. Raw object IDs are never written to the ledger, the remediation table or the API.
