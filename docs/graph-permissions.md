# Microsoft Graph permissions

Excommunicado (access reviews) reads a tenant through Microsoft Graph. This page lists every permission it asks for, why, and how to set up sign-in.

**Collection is read-only.** Every permission in the reader table is a `.Read.` permission, and the client only sends `GET` requests (`apps/api/adjudicator/graph_client.py`; a test asserts it). Write permissions for remediation are listed [in their own section](#the-remediation-app-optional-what-it-needs-and-why). They belong to a **separate** app registration and are never added to the reader.

Checked against Microsoft Learn on 2026-11-30: the [permissions reference](https://learn.microsoft.com/graph/permissions-reference) and the "Permissions" table of each API page linked below. Each entry is the least-privileged **application** permission that Microsoft lists for that call.

## The reader app: what it needs and why

| Permission (application) | Needed for | Calls | If it's missing |
| --- | --- | --- | --- |
| `User.Read.All` | Members and guests: name, UPN, type, enabled, created | [List users](https://learn.microsoft.com/graph/api/user-list) | **No snapshot.** The command stops and names this permission. |
| `AuditLog.Read.All` | Last sign-in date (`signInActivity`) | [List users](https://learn.microsoft.com/graph/api/user-list) with `$select=signInActivity` | Partial snapshot. Sign-in is **unknown** with the reason, never "never signed in". |
| `RoleManagement.Read.Directory` | Directory role definitions, active assignments, and PIM eligible assignments | [List roleAssignments](https://learn.microsoft.com/graph/api/rbacapplication-list-roleassignments), [List roleEligibilitySchedules](https://learn.microsoft.com/graph/api/rbacapplication-list-roleeligibilityschedules), [List roleDefinitions](https://learn.microsoft.com/graph/api/rbacapplication-list-roledefinitions) | Partial snapshot. No role data; PIM is unknown. |
| `GroupMember.Read.All` | Groups, their members and their owners | [List groups](https://learn.microsoft.com/graph/api/group-list), [List members](https://learn.microsoft.com/graph/api/group-list-members), [List owners](https://learn.microsoft.com/graph/api/group-list-owners) | Partial snapshot. No groups. |
| `Application.Read.All` | Enterprise apps, their Graph app permissions, app registrations, owners and credential expiry dates | [List servicePrincipals](https://learn.microsoft.com/graph/api/serviceprincipal-list), [List appRoleAssignments](https://learn.microsoft.com/graph/api/serviceprincipal-list-approleassignments), [List applications](https://learn.microsoft.com/graph/api/application-list), [List application owners](https://learn.microsoft.com/graph/api/application-list-owners) | Partial snapshot. No apps. |
| `LicenseAssignment.Read.All` | Which licences the tenant has, so sign-in and PIM can be reported as unknown for the right reason | [List subscribedSkus](https://learn.microsoft.com/graph/api/subscribedsku-list) | Partial snapshot. Licence-dependent data is still requested, and Graph's answer decides. |
| `Directory.Read.All` | Delegated permission grants (which apps act on users' behalf, with which scopes) | [List oauth2PermissionGrants](https://learn.microsoft.com/graph/api/oauth2permissiongrant-list) | Partial snapshot. No delegated grants. |
| `Policy.Read.All` | Conditional Access policies and named locations (`adj collect ca` only, since v5) | [List policies](https://learn.microsoft.com/graph/api/conditionalaccessroot-list-policies), [List namedLocations](https://learn.microsoft.com/graph/api/conditionalaccessroot-list-namedlocations) | No Conditional Access snapshot. The command stops and names this permission. Not needed for identity snapshots. Microsoft lists it as the least-privileged permission for both (checked 2026-12-13). |
| `Policy.Read.AuthenticationMethod` | The authentication methods policy: which sign-in methods are on, for whom (`adj collect auth-methods` only, since v5) | [Get authenticationMethodsPolicy](https://learn.microsoft.com/en-us/graph/api/authenticationmethodspolicy-get?view=graph-rest-1.0) | No authentication methods snapshot. The command stops and names this permission. Least privileged per Microsoft (checked 2026-12-13); `Policy.Read.All` also works. |
| `SecurityEvents.Read.All` | Microsoft Secure Score, one object per day; Microsoft keeps 90 days (`adj collect secure-score` only, since v5) | [List secureScores](https://learn.microsoft.com/en-us/graph/api/security-list-securescores) | No Secure Score. The command stops and names this permission. Least privileged per Microsoft (checked 2026-12-13). For delegated sign-in the person also needs Security Reader or Security Administrator. |
| `ConfigurationMonitoring.Read.All` | Microsoft TCM configuration monitors, baselines, monitoring results and drifts (`adj collect tcm` only) | [List configurationMonitors](https://learn.microsoft.com/graph/api/configurationmanagement-list-configurationmonitors), [List configurationDrifts](https://learn.microsoft.com/graph/api/configurationmanagement-list-configurationdrifts), [List configurationMonitoringResults](https://learn.microsoft.com/graph/api/configurationmanagement-list-configurationmonitoringresults) | No TCM collection. The command stops and names this permission. Not needed for identity snapshots. TCM also needs its own service principal: see `docs/tcm.md`. |

Notes from the reference:

- **`Directory.Read.All` is broad**, but it is read-only, and Microsoft lists it as the only application permission for `oauth2PermissionGrants`. Leave it out if you'd rather; snapshots are then marked partial and say exactly what is missing.
- **`GroupMember.Read.All`** is used rather than `GroupMember.ReadBasic.All` because the owners call needs it. In Graph v1.0, group member lists do not include service principals (a documented known issue), so an app's group memberships may be incomplete.
- **`RoleManagement.Read.Directory`** also covers `roleEligibilitySchedules`, so one permission serves both. `RoleEligibilitySchedule.Read.Directory` would be narrower, but it doesn't cover active assignments.
- **Group and app owners** are read with the same permissions listed above; nothing extra is needed.

### Licences

| Data | Needs | Without it |
| --- | --- | --- |
| Sign-in activity | Microsoft Entra ID P1 or P2 | Unknown: "Sign-in activity needs a Microsoft Entra ID P1 or P2 licence, and the tenant has none." |
| PIM eligible assignments | Microsoft Entra ID P2 | Unknown: "PIM eligible assignments need Microsoft Entra ID P2, and the tenant has none." |

Microsoft 365 Business Premium includes P1, but not P2. The fictional Harbourline tenant is in that position: sign-in is known, and PIM is unknown.

## Setting up sign-in (Daniel's step)

There are two ways to sign in. **Client secrets and stored passwords are not supported.** Certificates and tokens never go in the repo, logs, the database or exports.

### Option A: an app registration with a certificate (recommended, unattended)

1. **Create a key and certificate** outside the repo. The PEM must hold the unencrypted private key and the certificate. Keep it readable only by you.

   PowerShell (uses the `openssl.exe` that ships with Git for Windows):

   ```powershell
   $dir = "$env:USERPROFILE\.adjudicator"
   New-Item -ItemType Directory -Force $dir | Out-Null
   $openssl = "C:\Program Files\Git\usr\bin\openssl.exe"
   & $openssl req -x509 -newkey rsa:3072 -sha256 -days 365 -nodes -subj "/CN=adjudicator-graph-reader" -keyout "$dir\graph-reader.key" -out "$dir\graph-reader.crt"
   Get-Content "$dir\graph-reader.key", "$dir\graph-reader.crt" | Set-Content -Encoding ascii "$dir\graph-reader.pem"
   Remove-Item "$dir\graph-reader.key"
   icacls "$dir\graph-reader.pem" /inheritance:r /grant:r "${env:USERNAME}:R"
   ```

   bash:

   ```bash
   mkdir -p ~/.adjudicator && cd ~/.adjudicator
   openssl req -x509 -newkey rsa:3072 -sha256 -days 365 -nodes \
     -subj "/CN=adjudicator-graph-reader" -keyout graph-reader.key -out graph-reader.crt
   cat graph-reader.key graph-reader.crt > graph-reader.pem && rm graph-reader.key
   chmod 600 graph-reader.pem
   ```

2. **Register an app** in the Microsoft Entra admin center: *App registrations → New registration*, single tenant, no redirect URI. Name it something like "Adjudicator reader".
3. **Upload the public certificate** (`graph-reader.crt`, never the `.pem`) under *Certificates & secrets → Certificates*.
4. **Add the application permissions** from the table above (*API permissions → Add a permission → Microsoft Graph → Application permissions*), then **Grant admin consent**.
5. **Collect:**

   PowerShell:

   ```powershell
   $env:ADJ_GRAPH_CLIENT_ID = "<application (client) ID>"
   $env:ADJ_GRAPH_CERTIFICATE = "$env:USERPROFILE\.adjudicator\graph-reader.pem"
   adj collect identity --tenant <primary domain or tenant ID>
   ```

   bash:

   ```bash
   export ADJ_GRAPH_CLIENT_ID="<application (client) ID>"
   export ADJ_GRAPH_CERTIFICATE=~/.adjudicator/graph-reader.pem
   adj collect identity --tenant <primary domain or tenant ID>
   ```

The tenant must already exist in Adjudicator with its tenant ID (GUID), for example from an earlier Maester or ScubaGear import. The command refuses the fictional demo tenant.

### Option B: device code with your own account (interactive)

Use this when you'd rather not create a certificate. It runs as you, so your account needs a role that can read all of the above; **Global Reader** is enough.

1. Register an app as in step 2, and turn on *Authentication → Allow public client flows*.
2. Add the same permissions as **delegated** permissions, and grant admin consent.
3. Run `adj collect identity --tenant <tenant> --client-id <client ID> --device-code` and follow the sign-in prompt. The token stays in memory for that one command.

## The remediation app (optional): what it needs and why

Excommunication (approved revocations) is **script-first**: by default Adjudicator writes a PowerShell script and you run it, signed in as yourself, so it never holds write access. See [remediation.md](remediation.md).

Only **direct execution** (off unless `ADJ_ENABLE_REMEDIATION=1`) needs an app of its own. It must be a different app registration from the reader; `adj remediate` refuses to use the reader's client ID. Give it only the permissions for the kinds of access you revoke. The dry run reads the permissions from the access token and names any that are missing.

Checked against Microsoft Learn on 2026-11-30. Each entry is the least-privileged permission Microsoft lists for that call; the same names are used as delegated scopes by the script.

| Permission | Needed to | Call | Notes |
| --- | --- | --- | --- |
| `RoleManagement.ReadWrite.Directory` | Remove an active directory role assignment, and count Global Administrators live before removing one | [Delete unifiedRoleAssignment](https://learn.microsoft.com/graph/api/unifiedroleassignment-delete) | For delegated sign-in, the person also needs **Privileged Role Administrator**. It also covers PIM requests, so the next row isn't needed when this one is granted. |
| `RoleEligibilitySchedule.ReadWrite.Directory` | Remove an eligible (PIM) role assignment with an `adminRemove` request | [Create roleEligibilityScheduleRequests](https://learn.microsoft.com/graph/api/rbacapplication-post-roleeligibilityschedulerequests) | Only with Microsoft Entra ID P2. |
| `GroupMember.ReadWrite.All` | Remove a member from a group | [Remove member](https://learn.microsoft.com/graph/api/group-delete-members) | Always by reference (`/members/{id}/$ref`). Without `$ref`, Graph can delete the member object itself, so Adjudicator never sends that form. Role-assignable groups also need `RoleManagement.ReadWrite.Directory`. |
| `Group.ReadWrite.All` | Remove an owner from a group | [Remove owner](https://learn.microsoft.com/graph/api/group-delete-owners) | Microsoft refuses to remove a group's last owner; the batch then stops and says so. |
| `AppRoleAssignment.ReadWrite.All` | Remove an app permission (application role assignment) from an app | [Delete appRoleAssignedTo](https://learn.microsoft.com/graph/api/serviceprincipal-delete-approleassignedto) | Removes the assignment only; the app stays. |
| `DelegatedPermissionGrant.ReadWrite.All` | Remove delegated scopes from an app's grant, or the whole grant when none remain | [Update](https://learn.microsoft.com/graph/api/oauth2permissiongrant-update) or [delete](https://learn.microsoft.com/graph/api/oauth2permissiongrant-delete) an oAuth2PermissionGrant | Existing access tokens stay valid until they expire. |

**What it never asks for:** `User.ReadWrite.All`, `Directory.ReadWrite.All` or `Application.ReadWrite.All`. Adjudicator never deletes or disables an account, group or app, and every request is checked against an allow-list before it is sent.

### Setting up the remediation app (Daniel's step, only if you want direct execution)

1. Create a **second** certificate as in Option A, step 1, named for example `graph-remediation.pem`.
2. Register a second app, for example "Adjudicator remediation". Upload its public certificate.
3. Add only the application permissions from the table you need, and grant admin consent.
4. Turn the feature on and point at the app:

   PowerShell:

   ```powershell
   $env:ADJ_ENABLE_REMEDIATION = "1"
   $env:ADJ_REMEDIATION_CLIENT_ID = "<remediation app (client) ID>"
   $env:ADJ_REMEDIATION_CERTIFICATE = "$env:USERPROFILE\.adjudicator\graph-remediation.pem"
   adj remediate dry-run "Autumn access review"
   ```

   bash:

   ```bash
   export ADJ_ENABLE_REMEDIATION=1
   export ADJ_REMEDIATION_CLIENT_ID="<remediation app (client) ID>"
   export ADJ_REMEDIATION_CERTIFICATE=~/.adjudicator/graph-remediation.pem
   adj remediate dry-run "Autumn access review"
   ```

`--device-code` also works, with the permissions added as delegated permissions. Then the guardrail against acting on your own account protects the account you signed in with. Remove the app, or its consent, when you no longer need it.

## What happens to the data

- The raw snapshot is stored once, content-addressed under `data/`, and recorded in the ledger (evidence history) by its hash. It holds real names; it never leaves the machine.
- Everything the web app and API show is **redacted**: people appear as `user-…` tokens (the same tokens as in Maester details), object IDs as `id-…`. `adj identity whois <token>` resolves a token on this machine only.
- `--save PATH` also writes the raw, **unredacted** snapshot to a file. Keep that file out of the repo and out of shared folders.
