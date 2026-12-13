# Adjudicator v3 plan: "Notarised" (standards and independent proof)

v2 made Adjudicator the record every scanner and every tenant testifies into. But that record still has to be taken on trust in two ways: an auditor has to trust Adjudicator's own signing key (nobody independent saw *when* evidence existed), and the evidence only leaves in Adjudicator's own formats. v3 makes the record **independently provable** and **portable**: checkpoints anyone can verify, timestamps from a third party, a writ that verifies itself in the browser, and OSCAL in and out so the evidence lands in the tools auditors and agencies already use.

## Where v2 is weak

| # | Weakness | Why it matters |
|---|---|---|
| W1 | **Self-attested time.** Every ledger entry is signed by a key on the operator's machine. The operator could, in principle, regenerate the whole chain with back-dated entries and a new key. | "Prove it was secure all quarter" is only as strong as proof that the record existed during the quarter. An independent timestamp closes that gap. |
| W2 | **All-or-nothing verification.** Proving one evidence item means handing over and verifying the entire ledger (3,289 entries for a year of three tenants; see `docs/benchmarks.md`). | Auditors want to check one control's evidence without receiving every tenant's history. Multi-tenant (v2) makes this sharper: one tenant's auditor must not see another tenant's entries. |
| W3 | **Closed formats.** Writs are Adjudicator zips. Assessment results can't be imported into GRC tools (CISO Assistant, ServiceNow CAM, FedRAMP tooling) without retyping. | NIST's OSCAL is the machine-readable interchange format for catalogs, assessment results and POA&Ms; FedRAMP and ServiceNow already consume it. Without it, Adjudicator is a silo. |
| W4 | **verify.py needs Python.** An auditor without Python (or not allowed to run scripts) can't verify a writ. | The most important reader can't use the proof. |
| W5 | **Evidence requests are unstructured.** Auditors send request lists ("PBC lists"); today the operator maps each line to evidence by hand, outside Adjudicator. | That mapping is where audits lose days, and it's never recorded. |
| W0 | **Behind Maester 3.0.** Maester 3.0.0 (tagged 2026-11-30) reports a test that runs per object as a *family* of rows (`MT.1033.0` to `MT.1033.4`, each with `ParentId`), adds `NotRun` rows for tests that weren't selected, and a `NotApplicable` reason on skips. Adjudicator keeps the last row with a given ID, so one user's failure can be hidden by another's pass (already true for 2.x, which repeated the ID per user), and 3.0 instances become unmapped checks. | A parser that drops failures, or silently stops mapping the most important Maester tests, breaks the "evidence over claims" promise. |
| W6 | **One control at a time.** NIST publishes CSF 2.0 ↔ SP 800-53 mappings, but a result mapped to one framework doesn't count for another unless someone maps it twice. | More frameworks means more manual mapping, which is the work Adjudicator exists to remove. |

## Competition re-check (2026-12-13)

| Tool | Change since the v2 check | Effect on v3 |
|---|---|---|
| **Maester 2.3** (Oct 2026) and **3.0.0** (tag dated 2026-11-30; 3.1 in preview) | 2.3 adds 14 checks for AI-agent identities and aligns with CIS M365 Foundations v7 ([HubSite 365 summary](https://www.hubsite365.com/en-ww/crm-pages/maester-2-3-is-out-update-now.htm)). 3.0 changes the result rows: families with `ParentId`/`InstanceId`, `NotRun` rows with reason codes, `Format`, `ReasonCode` and schema 2.1 fields (checked in `powershell/internal/report/ConvertTo-MtMaesterResult.ps1` and `engine/Get-MtPesterRowAnnotation.ps1` at tag 3.0.0, commit c176c66). | **M0:** parser roll-up of families and repeated IDs, `NotRun` and `NotApplicable` handling, a 3.0 contract fixture. Agent-identity checks need mappings later (v4). |
| **ScubaGear v2.0.0** (released 22 Oct 2026, announced 27 Oct) | Direct REST calls, Power BI coverage, consolidated baseline. ([Help Net Security](https://helpnetsecurity.com/2026/10/28/cisa-scubagear-scubagoggles-update)) | Already supported (v2 M2). No change. |
| **NIST OSCAL 1.2.x** | 1.2.0 (Dec 2025) adds a **mapping** model; 1.2.1 and 1.2.2 references are published, with JSON schemas for every model. ([OSCAL reference](https://pages.nist.gov/OSCAL-Reference/models/v1.2.1/), [schemas mirror](https://sourceforge.net/projects/oscal.mirror/files/v1.2.0)) | Target OSCAL **1.2.x**; validate exports against the official JSON schemas in CI. The mapping model is the right home for CSF ↔ 800-53 crosswalks (M5). |
| **ServiceNow CAM** | Exports OSCAL Assessment Results with POA&M items as findings (Australia release, Mar 2026). ([ServiceNow docs](https://www.servicenow.com/docs/r/Z61H6JNUJXKe8NNPQzK7MQ/nYVUhHY10Z3U5_ta1HMIzA)) | Confirms AR findings + POA&M is what enterprise GRC tools read. Mirror their field use where OSCAL allows a choice. |
| **FedRAMP automation** | Publishes OSCAL POA&M and SAR guidance and templates. ([FedRAMP POA&M](https://automate.fedramp.gov/documentation/poam/3-working-with-oscal-files)) | Use as a second reference for POA&M structure; don't claim FedRAMP conformance. |
| **RFC 3161 timestamp authorities** | FreeTSA offers a free RFC 3161 service; DigiCert and Sectigo run public RFC 3161 endpoints for code signing. ([FreeTSA](https://freetsa.org/), [DigiCert](https://knowledge.digicert.com/generalinformation/INFO4231.html), [Sectigo](https://timestamp.sectigo.com)) | Opt-in, configurable TSA URL; no default endpoint is contacted without consent. Ship each TSA's root only if its licence allows, else document fetching it. |
| **RFC 9162 (Certificate Transparency 2.0)** | Defines Merkle tree hashing, inclusion and consistency proofs with verification algorithms. ([RFC 9162](https://www.rfc-editor.org/rfc/rfc9162.html)) | Use its tree and proof definitions exactly (domain-separated leaf and node hashes), so proofs are checkable with existing CT tooling and test vectors. |
| **Comp AI / CISO Assistant** | No relevant change found in this check. | Still interoperate (OSCAL) rather than compete. |

## v3 milestones

Each milestone is one branch with tests, merged when CI is green. Nothing releases until the v3 bars pass.

### M0. Plan and Maester 3.0 (W0)
- This plan.
- Maester parser `maester-2`: rows are grouped by `ParentId` (3.0 families) or repeated `Id` (2.x) into one result per test, with the worst outcome (fail, then error, then manual, then pass, then not applicable) and every instance named in the detail. `NotRun` rows are not results; a family never counts them. A skip with reason `NotApplicable` is `not_applicable`. Earlier runs keep their parser version (`maester-1`); an ADR records the change.
- A Maester 3.0 contract fixture (fictional, written from the 3.0.0 converter at a pinned commit) and the supported-versions table regenerated.

### M1. Merkle checkpoints and inclusion proofs (W2)
- An RFC 9162-style Merkle tree over ledger entry hashes (leaf = `SHA-256(0x00 || entry_hash)`, node = `SHA-256(0x01 || left || right)`).
- **Checkpoints:** a signed tree head (size, root, time) appended to the ledger on demand (`adj ledger checkpoint`) and automatically after each import batch; never more than one per minute.
- **Inclusion proofs** for any entry against any checkpoint, and **consistency proofs** between two checkpoints. Verification in pure Python, no dependencies.
- Property tests (Hypothesis): every entry verifies against every later checkpoint; any tampered leaf, sibling or root fails; consistency holds across appends. RFC 9162 test vectors where published.

### M2. Independent timestamps, opt-in (W1)
- RFC 3161 timestamp tokens on checkpoints from a configurable TSA. **Only the checkpoint root hash leaves the machine**, only when the owner turns it on and picks the TSA; documented in `docs/timestamps.md` and the threat model.
- Store the token in the ledger; verify it offline (signature, message imprint, nonce, TSA certificate chain against a configured root).
- No network in tests: a local fictional TSA (test-only key) issues tokens. Failure to reach a TSA never blocks an import; it's retried and shown.
- **Daniel's step:** none required; the default is off.

### M3. Writs that verify themselves (W2, W4)
- Writs carry, per included entry, its inclusion proof against the latest checkpoint (and its timestamp token when present), and **only the selected tenant's entries**.
- A self-contained `verify.html` in the writ: verifies Ed25519 signatures (WebCrypto), Merkle proofs and the timestamp imprint in the browser, with no network and no external scripts. Results must match `verify.py` exactly (tested in CI with Playwright on every sample writ, including tampered copies).

### M4. OSCAL out: Assessment Results and POA&M (W3)
- Export a writ's period as OSCAL **Assessment Results** (observations from check results with links to evidence hashes; findings per control with Adjudicator's named status and reasons) and a **POA&M** (failing and conflicting controls, plus exceptions as risk acceptances with deadlines).
- Validate every export against the official OSCAL 1.2.x JSON schemas (vendored, public domain) in CI. Fictional sample exports in `docs/sample-writ/`.
- Statuses map to OSCAL objective-status without inventing scores; the mapping is an ADR.

### M5. OSCAL in, and crosswalks (W3, W6)
- Import OSCAL **catalogs and profiles** (NIST SP 800-53 rev5 and CSF 2.0 are public domain) as Adjudicator frameworks, with profile resolution for baselines (Low, Moderate, High).
- Import NIST's published CSF 2.0 ↔ SP 800-53 mappings (OSCAL mapping model where available, else the published spreadsheet) as **derived** mappings: a check mapped to a CSF subcategory counts for its mapped 800-53 controls, labelled as derived, never as curated.

### M6. Evidence request lists (W5)
- Import an auditor's request list (CSV or XLSX, safe parsing as today). Map each request to controls and evidence (suggested, then approved by a person). Track **Provided / Partial / Missing** per request, with the evidence linked; export the answered list and include it in the writ.

## v3 bars (all must pass before v3.0.0)

- Merkle property tests and tamper tests for proofs, checkpoints and timestamp tokens.
- In-browser verification matches `verify.py` on every sample writ, untouched and tampered (Playwright in CI).
- Every OSCAL export validates against the official schemas in CI.
- A writ for one tenant contains no other tenant's entries (test).
- The year benchmark (`docs/benchmarks.md`) with checkpoints on stays within its targets; proof generation for one entry over 3,289 entries is measured and recorded.
- Demo, site, README and screenshots show a timestamped checkpoint and the in-browser verifier.

## Out of scope for v3

- Running a public transparency log or witness network (v10 at the earliest).
- Any TSA contacted by default, or any data beyond a checkpoint root sent to one.
- OSCAL System Security Plans (a full SSP is a GRC tool's job; Adjudicator supplies assessment evidence).
- FedRAMP conformance claims.
