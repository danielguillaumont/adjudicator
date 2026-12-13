# ADR 0020: Portfolio, tenant scope and one ledger chain

- Status: accepted
- Date: 2026-12-13

## Context

Adjudicator always stored several tenants, but the web app was built around one: only the Overview had a tenant picker, and with two tenants most screens failed with "Say which one with tenantId". MSPs and consultants who look after many tenants are among the likeliest users (v2 plan, M4). The scope is one operator looking after many tenants, not a hosted multi-customer service (out of scope for v2).

## Decision

**Tenant scope in the web app.**
- A tenant switcher sits in the top bar whenever there are two or more tenants. Its choice is kept in the browser (`localStorage`, key `adjudicator.tenant`) and can be shared as a `?tenant=<id>` link, which then becomes the remembered choice.
- Every API call the app makes carries the chosen tenant as `tenantId` (one place: `apiJson`), except calls that aren't about one tenant: sign-in, health, the tenant list, the portfolio and frameworks. Switching tenant reloads the page so no screen keeps another tenant's data.
- **"All tenants"** is no choice. Lists that span tenants (runs, ledger, portfolio) show every tenant; screens about one tenant show the first tenant by name, and name it in their header.

**API default.** Without `tenantId`, single-tenant endpoints use the first tenant by display name (then id) instead of refusing. That's the same default the Overview always used, and the switcher's "All tenants" relies on it. Ingest tokens are still bound to one tenant and ignore any other.

**Isolation is tested, not assumed.** A test seeds three tenants and asks every tenant-scoped read (runs, drift, ledger, identity snapshots, campaigns, alerts, overview, dockets, a control, exceptions, writs) for each tenant, failing if any row from another tenant comes back. Redaction salts, ingest tokens, alert channels and writs were already per tenant.

**Portfolio.** `GET /api/portfolio` and a Portfolio screen: one row per tenant with control counts per named status for a chosen framework, the last collection per source, active TCM drift, unreviewed privileged grants, the last writ, and plain "needs attention" lines. Sorted by the number of attention lines, then failing controls, quiet sources, drift and unreviewed access. A source is **quiet** after 7 days without a collection; a source never used isn't flagged (its controls already show No evidence). Drift and access show **unknown** (not zero) when the tenant has no TCM collection or no identity snapshot. No score. The plan's "next writ due" needs writ schedules, which don't exist yet; the portfolio shows the last writ instead.

**One ledger chain.** The ledger stays a single hash chain across tenants, filtered per tenant for display. Per-tenant chains would let a tenant's history be verified alone, but would split entries that belong to no tenant (catalog syncs, settings) and make cross-tenant ordering unprovable. Verification is cheap at this scale: `adj ledger verify` takes 0.8 s for the three-tenant demo (271 entries, 184 artifacts) on a laptop-class runner, measured 2026-12-13. Writs already carry their own proof of the entries they cite. Revisit if verify ever exceeds the v2 bar of 5 s on the demo data.

**Demo.** Two more fictional tenants with their own stories (`scripts/fixtures/generate_portfolio.py`): Larchmont Legal LLP, a 40-seat law firm on Business Premium whose collection stopped after day 73, and Ostrander Precision Manufacturing, a 400-seat manufacturer on E5 with Maester, Prowler and TCM and an active drift at the end. The static demo records every tenant chosen in the switcher.

## Consequences

- A request without `tenantId` no longer fails when there are several tenants. Scripts that relied on the refusal must pass `tenantId`.
- The static demo bundle grows; controls for the per-tenant recordings are limited to NIST CSF 2.0 and CIS.
- Choosing a tenant is a per-browser preference, not a permission: everyone who can sign in sees every tenant, as before.
