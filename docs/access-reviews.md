# Access reviews (Excommunicado campaigns)

An **access review** (a campaign) asks named reviewers to **keep** or **revoke** each access grant in a tenant. Every decision goes into the ledger (evidence history). A completed review becomes evidence for the access-review controls.

Access reviews are built from [identity snapshots](identity.md). Take one first with `adj collect identity`, or load the fictional demo with `adj demo seed --apply`.

## Starting a review

**Campaigns → New access review.** Choose:

- **What to review.** One or more kinds of access; see [review-rules.md](review-rules.md#which-items-a-campaign-contains) for how a grant is sorted into a kind:
  - privileged roles;
  - other directory roles;
  - guests;
  - app permissions;
  - memberships and ownerships of chosen groups.
- **A reviewer for each kind.** A name or role, such as "IT lead" or "Practice manager". Reviewers don't need an account.
- **A due date.** After it passes, the review shows as **Overdue** until it's completed.

The preview counts the items before you start. When you start, every matching grant in the **latest** identity snapshot is frozen as an item, with its recommendations, and the start is ledgered (`campaign.created`).

API: `POST /api/access/campaigns/preview`, then `POST /api/access/campaigns`.

## Deciding

The review screen has two panes: the items on the left, and the selected item's account, facts and recommendations on the right.

| Key | Decision |
| --- | --- |
| **K** | Keep |
| **R** | Revoke |
| **N** | Needs info |

- **Justifications.** Required for every revoke, and for keeping a privileged item. Optional otherwise.
- **Changing your mind.** Change a decision at any time until the review is completed. Each change is a new ledger entry.
- **Bulk decisions.** Tick several items, or **Select all shown** after filtering, and decide once. Each item still gets its own `review.decided` ledger entry, marked as bulk.
- **Recommendations** are suggestions from fixed rules; see [review-rules.md](review-rules.md). A reviewer can always disagree.

The ledger stores a SHA-256 of each justification rather than the text, so the entry can be verified without copying free text into every writ. The text itself is in the review's report.

## Offline reviewers

A manager who will never log in can review on paper.

1. Choose a reviewer and **Download sheet** (Excel or CSV). Only that reviewer's items are included, and the export is ledgered (`campaign.sheet_exported`).
2. The reviewer fills in **Decision** (`keep`, `revoke` or `needs info`) and **Justification**. Other columns must not change.
3. **Import decisions** with the filled-in file.

Each row carries a **check value**: an HMAC over the item ID, reviewer, account token, access and assignment type. The HMAC key is derived per campaign from a local secret (`data/keys/review-sheets.key`, created on first use with permissions 0600, never exported). On import:

- A row whose check doesn't match is refused, because it was edited or it comes from another campaign.
- So is a row for an item that isn't in this campaign, a duplicate row, an unknown decision, or a missing justification.
- **If any row is refused, nothing from the file is applied**, and the message lists the rows by number.
- Blank decisions are skipped, and rows that repeat the current decision change nothing.

Decisions from a sheet are recorded as "<Reviewer> (offline sheet)". The import is ledgered (`campaign.sheet_imported`), and so is each decision.

**File safety.** Sheets are capped at 5 MB.

- **XLSX** files are opened as zip archives with limits on the number of members, total size and compression ratio. Their XML is parsed with `defusedxml` with DTDs forbidden, so entity expansion and external entities are refused.
- **CSV** files must be UTF-8. Cells that would start a formula (`=`, `+`, `-`, `@`) are written with a leading apostrophe, which is removed on import.

## Completing

A review can be completed when every item is **keep** or **revoke** (none undecided or **needs info**). Completing:

1. freezes the decisions;
2. stores a JSON report as an artifact (`adjudicator.access-review.v2`), with redacted tokens only;
3. appends `campaign.completed` to the ledger;
4. attaches the report as evidence to the access-review controls, each with its own `document.added` entry:

| Framework | Controls |
| --- | --- |
| NIST CSF 2.0 | PR.AA-05 |
| SOC 2 (IDs only) | CC6.2, CC6.3 |
| ISO/IEC 27001:2022 (IDs only) | A.5.15, A.5.18 |

The report then appears in those dockets and in writs, like any other manual evidence. Manual evidence alone makes a control **Partial**, not Satisfied; see [statuses.md](statuses.md).

Completing also plans one revocation per revoke decision: **Excommunication (approved revocations)**. By default Adjudicator doesn't change your tenant: it writes a PowerShell script for you to run, and the next identity snapshot verifies each revocation. See [remediation.md](remediation.md) for the script, the guardrails and the optional direct execution.

In the completed review, each item also shows what the latest snapshot says now: **Unchanged**, **Changed since** or **Gone**.

## Coverage and staleness

The Campaigns screen and the Overview compare the latest snapshot with completed reviews. For each grant, the newest completed review whose scope covers it decides:

| Status | Meaning |
| --- | --- |
| **Unreviewed** | The grant appeared after that review. If no completed review covers its scope at all, it is unreviewed too, and is counted separately as never in a review's scope. |
| **Current** | The review saw the grant, and nothing about it has changed. |
| **Stale** | The review saw the grant, but it changed afterwards. Examples: the account was disabled, or a role assignment gained an end date. (A role going from eligible to active is a different grant, so it shows as unreviewed.) |

"Changed" means the grant's state hash differs. The hash covers whether the account is enabled, its kind, whether the access is privileged, and the grant's own attributes. A new sign-in doesn't make a grant stale.

The summary line counts privileged grants that are new since the last review, for example: "1 privileged grant unreviewed since the 20 Oct 2026 review." Grants that no review has ever covered are listed below it, but not counted in that line. They usually mean the last review's scope was narrow.

## Settings

**Campaigns → Review settings** holds what the rules need:

- recognised partner domains;
- break-glass accounts, chosen from the accounts holding Global Administrator in the latest snapshot;
- the Global Administrator limit.

Changes are ledgered (`access.settings_changed`) and apply to reviews started afterwards.

## Redaction

The access API never returns a raw object ID, UPN or display name of a person:

- People appear as the same `user-…` tokens as in snapshots and Maester details.
- Groups chosen for scope, and break-glass accounts, are passed as `id-…` tokens.
- Group and app names are shown, after passing through `redact()`.

Resolve a token on the local machine with `adj identity whois TOKEN`.

## API

| Method and path | What it does |
| --- | --- |
| `GET /api/access/settings`, `PUT /api/access/settings` | Read or change the review settings |
| `GET /api/access/groups` | Groups in the latest snapshot, by token, for choosing a scope |
| `GET /api/access/coverage` | Unreviewed, current and stale grants against completed reviews |
| `GET /api/access/campaigns`, `POST /api/access/campaigns` | List or start reviews |
| `POST /api/access/campaigns/preview` | Count the items a scope would hold |
| `GET /api/access/campaigns/{id}` | One review, with its items |
| `POST /api/access/campaigns/{id}/decisions` | Record a decision for one or more items |
| `POST /api/access/campaigns/{id}/sheets` | Download a reviewer sheet (`xlsx` or `csv`) |
| `POST /api/access/campaigns/{id}/sheets/import` | Import a filled-in sheet (all or nothing) |
| `POST /api/access/campaigns/{id}/complete` | Complete the review |
| `GET /api/access/campaigns/{id}/remediation` | What became of each revoke decision (tokens only) |
| `POST /api/access/campaigns/{id}/remediation/script` | Download the revocation script (needs `includeRawIds: true`; ledgered) |

Writes need the `X-Adjudicator-Client` header, like every other write.

## Risk, quality, delegation (v4)

- Every item has a risk level with reasons, and the queue shows High first ([risk.md](risk.md)).
- Each review shows how decisions were made, with flags such as a possible rubber stamp, and lets you delegate undecided items and record reminders ([review-quality.md](review-quality.md)).

