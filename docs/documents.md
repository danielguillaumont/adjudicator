# Policy documents

Track your policies and standards with an owner and a review cadence. A document past its review date makes the controls it supports **Stale** until it's reviewed again. Design: [ADR 0038](adr/0038-policy-documents.md).

## Add a document

On the **Policy documents** screen, give the title, owner, current version, how often it's reviewed (monthly, quarterly, twice a year, annually, every two years), when it was last reviewed, where it lives (optional) and the controls it supports, for example `nist-csf-2 GV.PO-01, iso-27001-2022 5.1`.

## States

| State | Meaning |
|---|---|
| **Current** | The next review is more than 30 days away. |
| **Due soon** | The next review is within 30 days. |
| **Overdue** | The next review date has passed. The controls it supports show as Stale, with the reason. |

## Record a review

On the screen, press **Record review** with who reviewed it and the version. From the command line:

```powershell
adj documents review --title "Information security policy" --reviewer "Practice manager" --version 3.2 --note "Annual review"
```

Each review is recorded in the ledger. `adj documents list --fail-on-overdue` exits 1 when a review is overdue, for a scheduled job.

## Reminders

Add the **Policy documents due for review** alert kind to a channel ([alerts.md](alerts.md)). You get one reminder when a document is due within 30 days and one when it's overdue.

## In writs

`documents/policy-documents.json` holds each document as it stood at the end of the period, with every review, and the summary page has a "Policy documents" section.
