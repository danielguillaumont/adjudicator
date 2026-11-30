# ADR 0002: Reuse the engine patterns, rewrite the domain

- Status: accepted
- Date: 2026-11-30

## Context

The Continental v0.3.0 had a working requirement → evidence → human review engine, source fingerprinting, grounded AI extraction with exact-excerpt validation, a design system, CI and screenshot tooling. Its data model (Profile, Experience, Project, Skill, Opportunity, Requirement) was career-specific and tangled with those patterns in FastAPI route modules.

## Decision

Keep the **patterns**, rewrite the **code** around a new domain:

| Kept as | From |
| --- | --- |
| `adjudicator/provenance.py` (SHA-256, canonical JSON, fingerprints) | source fingerprinting in the opportunity and review modules |
| `adjudicator/reviews.py` (fingerprint + freshness → current/stale with reasons) | `evidence_reviews.py` snapshot fingerprints |
| `adjudicator/grounded_extraction.py` (consent, provider protocol, verbatim-excerpt check, deterministic fake provider) | `dossier_extraction.py` |
| App shell, sidebar, context bar, design tokens, fonts | web shell |
| Bounded request helper with "unknown outcome on timeout" | `dossier-request.ts` |

The new modules are **pure** (no FastAPI imports) so they are unit-testable, as `CLAUDE.md` requires.

Deleted with their features (they remain in git history and the `continental-final` / `v0.3.0` tags): all career API modules, pages, components, migrations and their tests.

The v0.3 screenshot scripts were Dossier-specific, hand-rolled CDP clients. They are archived under `docs/archive/continental/scripts/` and will be re-implemented in Phase 6 on Playwright (already needed for e2e tests), keeping the original idea: verify the page shows the expected identity before capturing, and record checksums in a manifest.

## Consequences

- The baseline test count drops (126 API + 129 web/script tests at v0.3.0) and is rebuilt phase by phase around the new domain.
- Web pages fetch through a same-origin `/api` proxy route, so the API URL is a runtime setting (`ADJ_API_URL`) rather than a build-time `NEXT_PUBLIC_` value. This makes the Docker image portable.
