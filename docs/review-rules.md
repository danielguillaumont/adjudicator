# Access review recommendations

When an access review (campaign) starts, every item gets **recommendations**. These come from fixed rules: there is no AI and no score, and each rule explains itself in one sentence. A recommendation is a suggestion only. The reviewer decides **keep**, **revoke** or **needs info**.

The rules read the identity snapshot the campaign was created from, plus three settings on the Campaigns screen:

- **Recognised partner domains:** where guests are expected to come from.
- **Break-glass accounts:** emergency Global Administrator accounts that are permanent by design.
- **Global Administrator limit:** 4 by default. Microsoft recommends fewer than five.

The code is `apps/api/adjudicator/access_review.py`, and each rule has a test against the fictional Harbourline story in `tests/test_access_review.py`.

| Code | When it applies | Suggests | Example message |
| --- | --- | --- | --- |
| `disabled_role_holder` | A disabled account still holds a directory role (active or eligible). | Revoke | This account is disabled but still holds Global Administrator. |
| `guest_inactive` | A guest's last sign-in is **known** and is 90 or more days before the snapshot. | Revoke | This guest hasn't signed in for 118 days (last on 1 Aug 2026). |
| `global_admin_count` | More accounts hold Global Administrator (active) than the tenant's limit. Shown on every Global Administrator item. | Review | 7 accounts hold Global Administrator, more than this tenant's limit of 4 (Microsoft recommends fewer than five). |
| `standing_admin` | A person has a permanent (active) privileged role, the tenant has Entra ID P2 so the role could be eligible through PIM instead, and the account isn't a break-glass account. | Review | Permanent Security Administrator assignment, although the tenant has Entra ID P2, so it could be eligible through PIM instead. |
| `app_privileged_no_owner` | An app registered in the tenant has a high-privilege Microsoft Graph permission and no owner. | Revoke | Legacy backup agent has Microsoft Graph: Directory.ReadWrite.All and no owner to answer for it. |
| `credential_expiring` | An app registered in the tenant has a secret or certificate that ends within 30 days of the snapshot. Shown on each of the app's permissions. | Review | A credential of Payroll export (fictional) expires on 6 Dec 2026, within 30 days. |
| `guest_unrecognised_domain` | A guest's home domain isn't a recognised partner domain, or a subdomain of one. Only applies once partner domains are set. | Revoke | This guest is from oldvendor-imaging.example, which isn't a recognised partner domain. |
| `tier0_path` | The grant is a tier-0 role at directory scope, a Graph permission as good as Global Administrator, or membership or ownership of a group on a path to one ([tier0.md](tier0.md)). | Review | This grant is on a path to Global Administrator: Tier-0 admins: holds Global Administrator (active). |
| `sod_conflict` | The principal matches a separation-of-duties rule and this grant carries one of its sides ([sod.md](sod.md)). | Review | Separation of duties: … matches SOD-ENTRA-01 (Assign roles and control apps). Assigns roles: Privileged Role Administrator (active); Controls apps: Cloud Application Administrator (active). |
| `break_glass` | The account is marked as a break-glass account. | Keep | Marked as a break-glass account: keep it, and make sure every sign-in is alerted on. |

## What the rules never do

- **Guess at sign-in.** If the licence doesn't provide sign-in data, or Entra has no sign-in recorded, `guest_inactive` doesn't apply. Unknown is never treated as inactive (see [statuses.md](statuses.md)).
- **Assume a PIM licence.** `standing_admin` only applies when the snapshot shows the tenant can use PIM. The fictional tenant has P1 only, so it never fires there.
- **Decide.** Recommendations are frozen with the item when the campaign starts. A person records every decision, and each decision is a ledger entry.

## Which items a campaign contains

A campaign's scope picks one or more groups of items. A grant belongs to the first group below that applies and is in scope.

1. **Privileged roles:** active or eligible assignments of a directory role that Microsoft labels privileged.
2. **Other directory roles:** the remaining role assignments.
3. **App permissions:** application permissions and delegated permission grants.
4. **Guests:** anything a guest holds, typically group memberships.
5. **Group memberships:** memberships and ownerships of the groups you choose.

For example, a guest's membership of a chosen group is reviewed under **Guests** when guests are in scope. Otherwise it is reviewed under **Group memberships**.

## Justifications

- **Revoke:** a justification is always required.
- **Keep on a privileged item:** a justification is required.
- **Keep on anything else, or needs info:** a justification is optional.
