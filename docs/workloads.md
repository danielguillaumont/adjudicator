# Workload identities

The **Workload identities** screen (Excommunicado section) lists every app and service principal from the latest identity snapshot with a named level and the reasons for it. It needs no extra Graph permission: it reads the snapshot you already collect.

| Level | Means |
| --- | --- |
| **Critical** | Holds a Microsoft Graph application permission as good as Global Administrator: `RoleManagement.ReadWrite.Directory`, `AppRoleAssignment.ReadWrite.All`, `Application.ReadWrite.All` or `Policy.ReadWrite.PermissionGrant`. |
| **High** | Holds other high-impact permissions (for example `Directory.ReadWrite.All`, `Mail.ReadWrite`, `Sites.FullControl.All`), has such scopes consented for all users, or is powerful and has no owner. |
| **Medium** | For example: a powerful app registered in another organisation's tenant, an owner-less app with permissions, a credential valid for more than two years, a client secret on a powerful app. |
| **Low** | For example: a client secret, a credential expiring within 30 days, only expired credentials. |
| **None** | Nothing granted here and nothing to flag. |

Whether an app is still used is shown as **unknown**: Adjudicator doesn't collect service principal sign-ins, and never guesses. Writs carry the same assessment in `identity/workloads.json`.

Why these permissions, with sources: [ADR 0029](adr/0029-workload-identities.md).
