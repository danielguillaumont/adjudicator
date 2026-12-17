# ADR 0038: Policy documents with review cadences

- Status: accepted
- Date: 2026-12-17

## Context

v5 plan, W5 and M4. Documents could be attached to a control as evidence, but nothing tracked whether a policy was still current. "Policies are reviewed at least annually" is a control in SOC 2 (CC5.3, by ID) and ISO 27001 (5.1, by ID), and the owner had to remember it.

## Decision

- **A policy document** has a title, an owner, a review cadence (30 to 1,095 days, or a named one such as "annually"), an optional location (where the approved copy lives) and the controls it supports. It holds no file: the approved copy stays where the organisation keeps it, and files can still be attached to a control as before.
- **Reviews are rulings on the document:** who reviewed which version, when, and an optional note. Each is ledgered (`document.reviewed`), as is adding a document (`document.registered`). Owner and reviewer names are hashed in ledger payloads, like exception owners. Reviews are recorded in order and can't be dated in the future.
- **States are named:** *Current*, *Due soon* (within 30 days of the next review), *Overdue* (past it). There's no percentage.
- **Status effect.** A document counts as manual evidence for each control it supports. Past its next review date it adds the existing **Stale** overlay with the reason ("Policy document “Information security policy” was due for review on 2026-10-30."). The status itself (Partial, Satisfied…) doesn't change, as with stale scanner results. Documents are part of the ruling fingerprint, so a new review shows as a change to rulings made before it.
- **Reminders** use the existing alert channels (Teams, generic webhook): a new alert kind, `document_review`, with one reminder when a document is due soon and one when it's overdue, each delivered once per channel.
- **Where it shows:** a **Policy documents** screen (states, history, record a review, add a document), `GET/POST /api/documents`, `POST /api/documents/{id}/reviews`, `adj documents list [--fail-on-overdue]` and `adj documents review`, and `documents/policy-documents.json` plus a summary section in writs.

## Consequences

- The demo's information security policy was due on 30 October and wasn't reviewed, so NIST CSF GV.PO-01 (and ISO 27001 5.1, SOC 2 CC5.3, by ID) show as Stale with that reason. Recording the review clears it from that moment.
- Policy documents aren't in the policy repository (ADR 0037) yet: they're records of reviews that happened, not configuration. Adding them there is possible later.
