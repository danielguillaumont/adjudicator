# Separation of duties

**Separation of duties** (Excommunicado → Separation of duties) lists people who hold both sides of a combination one person shouldn't have.

## Rules

Rules are TOML files. Built-in ones are in `catalogs/sod/`; add your own in your data folder's `sod/` directory (for example `data/sod/finance.toml`). Each file holds one or more rules:

```toml
[[rule]]
id = "SOD-FIN-01"
title = "Submit and approve payments"
why = "One person could pay anyone."
frameworks = { soc2-tsc-2017 = ["CC6.3"], iso-27001-2022 = ["5.3"] }

  [[rule.side]]
  name = "Submits payments"
  groups = ["Payments - submit"]

  [[rule.side]]
  name = "Approves payments"
  groups = ["Payments - approve"]

  [[rule.source]]
  title = "Our payments policy, section 4"
  url = "https://intranet.example/policies/payments"
```

A side can list `roles` (directory role names), `groups` (display names) and `permissions` (Microsoft Graph application permission values); holding any one of them holds the side. Names compare case-insensitively.

- Roles count at directory scope, active or eligible through PIM.
- Groups count when nested, and a role held by a group counts for its members.

## Testing rules

Add an `expect` block naming fictional holders in a fixture, then run `adj sod test`:

```toml
  [rule.expect]
  fixture = "pemberton-identity"
  match = ["Mira Castellan"]
  no_match = ["Rafe Kavanagh"]
```

`adj sod list` shows the loaded rules.

## Where matches show

- The Separation of duties screen and `GET /api/identity/snapshots/{id}/sod`.
- Access reviews: each grant that carries a side gets the `sod_conflict` recommendation ([review-rules.md](review-rules.md)).
- Writs: `identity/sod.json` and a section in the summary.

Design and sources: [ADR 0031](adr/0031-separation-of-duties-rules.md).
