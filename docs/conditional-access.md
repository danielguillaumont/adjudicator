# Conditional Access

Adjudicator keeps a signed history of your Conditional Access policies: each policy in plain English, as it stood on every snapshot, and every change between them.

```bash
adj collect ca --tenant contoso.example --certificate cert.pem   # read-only, Policy.Read.All
adj ca show                                                     # the latest policies, in plain English
adj ca import saved.json                                        # a collection saved with --save
```

Collect daily (the collector script or a scheduled task) and every change shows up the next day. A collection identical to the last one stores nothing.

## What you see

On the **Conditional Access** screen:

- **Each policy in one sentence**, for example: "Requires multifactor authentication for all users except group Break-glass accounts, for all cloud apps." On, Off or Report-only beside it.
- **Every change**, newest first: "Require MFA for all users: On → Off", "users excluded: added group Reception", "grant: “Requires multifactor authentication” → “Blocks access”".
- Any earlier snapshot, to see the policies as they stood that day.

People appear as redacted tokens; groups, roles, apps and named locations by name.

## Checks on policies

Custom checks can target `ca_policies` ([checks.md](checks.md)). Fields: `label`, `name`, `state`, `enabled`, `report_only`, `users_include`, `users_exclude`, `apps_include`, `apps_exclude`, `client_apps`, `grant_controls`, `blocks`, `requires_mfa`, `authentication_strength`, `all_users`, `all_apps`, `legacy_clients`, `risk_based`, `sign_in_risk`, `user_risk`. Two are built in: an enforced block on legacy authentication, and an enforced MFA policy for all users on all apps. Report-only and off don't count.

An example of your own, using your break-glass group's name:

```toml
[[check]]
id = "CHK-OURS-02"
title = "Break-glass accounts are excluded from every enforced policy"
why = "If a policy locks everyone out, the emergency accounts must still get in."
target = "ca_policies"
select = [{ field = "enabled", op = "is_true" }]
require = [{ field = "users_exclude", op = "contains", value = "group Break-glass accounts" }]
controls = { nist-csf-2 = ["PR.AA-05"] }
```

## In writs

`configuration/conditional-access.json` holds the policies at the end of the period and every change seen during it; the summary lists the changes.

Permission and setup: [graph-permissions.md](graph-permissions.md). Design and sources: [ADR 0035](adr/0035-conditional-access-snapshots.md).
