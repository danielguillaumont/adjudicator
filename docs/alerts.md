# Alerts

Adjudicator can post alerts to a **generic webhook** (JSON) or to **Microsoft Teams** (a Workflows webhook). Set them up under **Setup → Alerts**.

## What is alerted

| Alert | When |
| --- | --- |
| New privileged access since the last access review | A privileged grant appears in the latest identity snapshot after the last completed review that covered it, for example a new Global Administrator. |
| Checks that got worse (drift) | A mapped check got worse between two runs of the same tool (for example, passed then failed) in the last 7 days. |
| Stale rulings | A ruling (attestation) is past its review date, or its evidence changed. |
| Overdue access reviews | An access review (campaign) is still open after its due date. |
| App credentials expiring within 30 days | An app registration's secret or certificate ends within 30 days of the latest snapshot. |
| Policy documents due for review within 30 days or overdue | A policy document's next review date is within 30 days, or has passed ([documents.md](documents.md)). One reminder when it's due soon and one when it's overdue. |

Each alert goes to a channel **once**. Each channel chooses which kinds it receives.

## When alerts are sent

- After every import (upload, collector or ingest) and every identity snapshot.
- When you run `adj alerts run`, or press **Send new alerts now**. Schedule `adj alerts run` daily so overdue reviews and expiring credentials are noticed without an import ([collection.md](collection.md)).

Each time, a channel gets **one message** listing what's new (up to 20 alerts, then "and N more"). If delivery fails, nothing is marked as sent, so the next run tries again. The channel shows its last attempt and the reason it failed.

## Trying it safely

- **Current alerts** on the Alerts screen is a **dry run**: it lists every alert that holds now, and how many each channel would be sent. Nothing is sent from that list. `adj alerts run --dry-run` does the same in the CLI.
- **Send test** posts one message, clearly marked as a test, and marks nothing as sent.

## Microsoft Teams

Office 365 connectors in Teams were retired in May 2026, so use the **Workflows** app:

1. In the channel, open **Workflows**.
2. Choose **"Post to a channel when a webhook request is received"**.
3. Copy the URL it gives you, and paste it into Adjudicator with the type **Microsoft Teams**.

Adjudicator posts an Adaptive Card (version 1.2): a headline, then each alert's kind, title and detail. When `ADJ_PUBLIC_URL` is set, the card has a button that opens Adjudicator.

## Generic webhook

Adjudicator sends `POST`, `Content-Type: application/json`:

```json
{
  "source": "adjudicator",
  "schemaVersion": 1,
  "test": false,
  "tenant": "Harbourline Dental Group (fictional)",
  "sentAt": "2026-11-27T12:00:00+00:00",
  "summary": "1 new alert for Harbourline Dental Group (fictional)",
  "alerts": [
    {
      "key": "privileged-grant:3f0c…",
      "kind": "privileged_grant",
      "kindLabel": "New privileged access since the last access review",
      "title": "user-1a2b3c4d5e6f: Global Administrator (active role)",
      "detail": "Appeared after the access review completed on 20 Oct 2026. Seen in the identity snapshot of 27 Nov 2026.",
      "link": "https://adjudicator.example/access/campaigns",
      "occurredAt": "2026-11-27T06:00:00+00:00"
    }
  ],
  "notShown": 0
}
```

Any `2xx` answer counts as delivered. Redirects are not followed, and the timeout is 10 seconds.

## Privacy and security

- **Redacted data only.** People appear as `user-…` tokens, the same ones the app shows. Group and app names pass through the same redaction. Raw object IDs, UPNs and emails never leave.
- **The webhook URL is a secret.** Teams URLs carry a signature. Adjudicator stores the URL but shows only its host afterwards, and never writes it to the ledger or the logs. Adding and removing channels is recorded in the ledger, without the URL.
- **HTTPS only**, except `http://127.0.0.1` and `http://localhost` (for a local receiver).
- Alerts never change anything. There is no remediation through webhooks.
