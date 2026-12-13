# ADR 0028: Evidence request lists

- Status: accepted
- Date: 2026-12-13

## Context

v3 plan, W5 and M6. Audits arrive as a list of requests, and answering it is manual work even when the evidence is already in the ledger.

## Decision

- **Model** (migration 0011): `request_lists` (tenant, title, redacted auditor, optional framework, source file and SHA-256), `evidence_requests` (position, ref, redacted text and control hint, due date) and `request_links` (to one control or one attached document; origin `suggested` or `owner`; status pending/approved/rejected; who decided).
- **Import** reuses the hardened sheet reader (defusedxml, zip limits, CSV injection handling) and finds the header row by its request column. Text is redacted with the tenant salt before storage.
- **Suggestions** are deterministic: controls whose reference appears in the request or its control column (numeric-only refs only when the list names a framework) and documents sharing at least two significant title words. No AI. Suggestions don't count until approved.
- **Status** is computed, not stored: Provided if every approved link has current evidence, Partial if some do, Missing otherwise. Current evidence: a control whose status isn't No evidence and isn't stale, or an attached document. The control's own status is shown beside it; a failure is evidence and stays visible.
- **Ledger:** `requests.imported` and `request.decided` (including owner links). Links can be decided only by the tenant that owns the list.
- **Export:** CSV and a two-sheet XLSX (answers and an About sheet). Writs include every list of the tenant (auditors usually send theirs after the period ends), answered with the evidence as it stood at the end of the period, under `requests/` with a `requests.json` index, covered by the signed manifest.
- **Demo:** `seed_requests` imports a fictional list and confirms some suggestions, so the screen shows all three statuses.

## Consequences

- An auditor's list can be answered and re-answered as evidence changes, and each answer is traceable to ledgered evidence.
- Linking other documents (not suggested) is API and CLI only for now; the screen offers approve and reject.
