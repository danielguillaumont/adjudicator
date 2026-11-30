# ADR 0007: Framework catalogs, mappings and AI suggestions

- **Status:** Accepted
- **Date:** 2026-11-30
- **Phase:** 4

## Context

Phase 4 ships framework catalogs, curated check-to-control mappings and AI-suggested mappings (BUILD_PLAN §Phase 4). Three frameworks are licensed (CIS, SOC 2, ISO 27001), and the build rules say never to copy their text. Mappings decide statuses, so changes to them must be provable.

## Decisions

1. **YAML catalogs, validated without a schema library.** `adjudicator/catalogs.py` checks every field by hand: required licence and https source, unknown fields refused, unique refs. For `text_included: false` catalogs, only `ref`, `family` and a title of at most 60 characters are allowed. The one new runtime dependency is PyYAML (`safe_load` only). CI runs `adj catalog validate` and the tests.
2. **Licensed frameworks ship IDs plus titles written for this project.** The CIS IDs are the 144 recommendations Maester's MIT-licensed tests cover (v7.0.0), recorded in `scripts/catalogs/cis-m365-ids.json`. The ISO and SOC 2 IDs are the public numbering. Owners can attach their own text locally (`controls.owner_text`). It is never sent to an AI provider or exported by default.
3. **NIST CSF 2.0 is extracted from the publication.** The NIST CPRT JSON export was not reachable from this environment (HTTP 503), so `scripts/catalogs/extract_nist_csf.py` parses Appendix A of CSWP 29 (`pdftotext -layout`). The output is committed, along with a test of the parser.
4. **Sync is additive and ledgered.** `sync_catalogs` adds and updates but never deletes, and never changes the status of a mapping that already exists. A sync that changes anything appends `catalog.synced` with every file's SHA-256. `adj db upgrade` runs the sync, so a fresh install has frameworks. The Compose ledger therefore has 99 entries after the demo seed: the sync, the tenant and 97 runs.
5. **Curated and automatic mappings start approved; AI suggestions start pending.** Only owner decisions (`decide_mapping`, `add_owner_mapping`) change a status, and each appends `mapping.decided`. The entry stores hashes of the rationale, excerpt and note rather than the free text. Suggestions themselves aren't ledgered, because they have no effect until decided.
6. **Grounding is all-or-nothing.** The model gets one check (ref and title) and one full-text framework. Every proposed control must exist, and every excerpt must occur verbatim in that control's text. Otherwise the whole answer is rejected. IDs-only frameworks are refused, because there is nothing to ground against.
7. **Providers use the standard library over HTTPS.** Anthropic (Messages API with `output_config.format` JSON schema) and OpenAI (Responses API with a strict JSON schema) are called with `urllib`, as the original extraction flow was. The official SDKs would add dependency trees for an optional, off-by-default feature, and the repo rules prefer the standard library. The trade-off: SDK retries and typed errors are not available, so failures are mapped to plain messages by HTTP status and response bodies are never read. The model name and key come only from configuration. The HTTP layer is injectable, so tests never touch the network.
8. **An offline provider (`ADJ_AI_PROVIDER=fake`)** picks the control sharing the most words with the check title and quotes its full text. The demo seed uses it to put three labelled, pending examples in the review queue. It never pretends to be a model.

## Consequences

- Removing a control from a catalog leaves it in the database. Retiring controls needs a deliberate, ledgered step later.
- Catalog placeholder checks (for example Maester CIS tests never imported) show as mapped but will have no evidence. Phase 5 statuses report that as **No evidence**, never as passing.
