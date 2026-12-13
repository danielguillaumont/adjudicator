# Custom checks

Write your own rules as data and Adjudicator judges them against the latest identity snapshot, like a scanner's results: ledgered, mapped to controls, stale when old, and in every writ.

```bash
adj checks list                                   # the loaded checks, each with its rule in plain words
adj checks test                                   # every check's cases must give their expected outcome
adj checks run --tenant harbourline.example       # evaluate and import the results as a run
```

Built-in checks are in `catalogs/checks/`. Put your own in your data folder's `checks/` directory, for example `data/checks/ours.toml`:

```toml
[[check]]
id = "CHK-OURS-01"
title = "No disabled account holds anything privileged"
why = "Disabled accounts should be cleaned up, not left holding roles."
target = "grants"
select = [
  { field = "resource.privileged", op = "is_true" },
  { field = "principal.enabled", op = "is_false" },
]
forbid = true
controls = { nist-csf-2 = ["PR.AA-05"] }

  [[check.case]]
  name = "nothing disabled"
  expect = "pass"
  records = []

  [[check.case]]
  name = "a disabled admin"
  expect = "fail"
  records = [{ label = "ann", "resource.privileged" = true, "principal.enabled" = false }]
```

## What must hold

- `forbid = true`: no record matches `select`.
- `require = [...]`: every record that matches `select` also meets these conditions.
- `min_count = N`: at least N records match (and meet `require`, if given).

## Operators

`equals`, `not_equals`, `in`, `not_in` (a list value), `contains`, `not_contains` (text or list), `matches` (a glob such as `svc-*`), `at_least`, `at_most` (numbers), `is_true`, `is_false`, `exists`, `missing`. Text compares case-insensitively. There is nothing else: no expressions, no scripts.

## Fields

| Target | Fields |
| --- | --- |
| `grants` (one per role, group membership or app permission) | `label`, `principal.kind` (member, guest, group, service_principal), `principal.enabled`, `principal.guest`, `principal.home_domain`, `principal.days_since_sign_in`, `principal.break_glass`, `principal.tier0`, `principal.owner_count`, `resource.kind` (directory_role, group, app_role, oauth_scope), `resource.name`, `resource.privileged`, `resource.tier0`, `assignment`, `scope` |
| `ca_policies` (one per Conditional Access policy, from the latest snapshot; see [conditional-access.md](conditional-access.md)) | `label`, `name`, `state`, `enabled`, `report_only`, `users_include`, `users_exclude`, `apps_include`, `apps_exclude`, `client_apps`, `grant_controls`, `blocks`, `requires_mfa`, `authentication_strength`, `all_users`, `all_apps`, `legacy_clients`, `risk_based`, `sign_in_risk`, `user_risk` |
| `auth_methods` (one per sign-in method, from the latest authentication methods snapshot; see [posture.md](posture.md)) | `label`, `method`, `enabled`, `weak` (SMS or voice call), `include`, `exclude`, `all_users` (missing when Microsoft doesn't report who for) |
| `principals` (one per user, guest, group or app) | `label`, `kind`, `enabled`, `guest`, `home_domain`, `days_since_sign_in`, `break_glass`, `tier0`, `owner_count`, `roles` (directory-scope role names), `groups` (direct group names), `permissions` (application permission values) |

A field the snapshot doesn't know (sign-in without the licence, for example) is left out. A condition on it is **unknown**: the check reports which records it couldn't decide, and the result is imported as Skipped, never as Pass.

## Cases

Every check needs at least one `pass` and one `fail` case of fictional records. `adj checks test` fails, naming the case, when one gives a different outcome.

## Mappings

Built-in checks map to the controls they name when the catalogs sync. Your own are mapped by `adj checks run` the first time it sees them, as owner mappings recorded in the ledger. Reject one in Frameworks like any other mapping; a rejection sticks.

Design: [ADR 0034](adr/0034-custom-checks-as-data.md).
