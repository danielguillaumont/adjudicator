# Review quality

An access review's report shows what was decided. **Review quality** (on each access review's screen, and in its completed report) shows how: for each reviewer, how many decisions, how many kept and revoked, how many in bulk or from a sheet, and how fast they came.

It's evidence and a prompt to look, never a penalty: nothing here changes a decision or stops a review being completed.

## Flags

| Flag | When it shows |
| --- | --- |
| Kept all items | 20 or more items, none revoked. |
| Fast | Half the one-at-a-time decisions in the app came within 5 seconds of the previous one (needs 20 or more). Sheet imports and bulk actions don't count towards pace. |
| Mostly bulk | 80 % or more of the decisions were bulk actions (20 or more items). |
| High-risk kept in bulk | A High-risk item ([risk.md](risk.md)) was kept as part of a bulk action. |

**Possible rubber stamp** shows when a reviewer kept every item *and* was fast or mostly used bulk actions. The flags that fired are listed with it.

A grant **kept by the same reviewer three or more reviews running** is noted too: worth a second pair of eyes.

## Delegation and reminders

- Select undecided items and **Delegate** them to another reviewer. Items that already have a decision stay with whoever decided them. Each delegation is ledgered.
- **Record a reminder** ledgers who still has items waiting and how many. Adjudicator doesn't send it: pass it on by email or chat.

## In evidence

When a review is completed, its report (`adjudicator.access-review.v2`) includes each item's risk level and the review-quality summary, with reviewer names redacted. Writs carry the report with the review's controls, and the summary lists each review in the period with its flags.

Design: [ADR 0033](adr/0033-review-quality-evidence.md).
