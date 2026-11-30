# Adjudicator — Design Principles

## North star

Adjudicator should feel like the auditor's desk: calm, exact and trustworthy, built with the restraint of a serious security product.

**85% professional security software · 10% editorial typography · 5% theme.**

The theme (Ledger, Docket, Ruling, Writ, Excommunicado, Campaign, Excommunication) is felt more than announced. Every themed term has a plain-English label beside it.

---

## 1. Professional before themed

Nobody should need to know the film to use the product. A themed word never replaces an obvious control: "Ruling (attestation)", never just "Ruling". Avoid decorative imagery, quotes and role-play language.

## 2. Dark, not black

Layered charcoal surfaces, warm ivory text and a restrained antique gold accent. Gold is the brand, **not** success; statuses keep their own colours.

## 3. Honest statuses, no scores

Controls are Satisfied, Partial, Failing, No evidence, Stale or Excepted, each with a reason. Access-review decisions are Current, Stale or Unreviewed. There are no percentage scores, except measured period coverage ("Satisfied on 84 of 90 days"). A day without a run is **unknown**, never assumed passing.

## 4. Say it once, plainly

One sentence of caveat where it genuinely matters; the full rules live in `docs/statuses.md`. Do not hedge every screen.

## 5. Dense, not crowded

Controls, check results, runs and grants are dense data. Prefer rows, alignment and typography over cards. Use cards only for distinct objects (a ruling, an exception, an approval).

## 6. One obvious next action

Each screen has at most one primary (gold) action: Import run, Record ruling, Export writ, Start campaign.

## 7. Evidence is inspectable

Every status links to the check results behind it, every check result to its run, every run to its artifact hash and ledger entry. The UI should always answer "why does Adjudicator say this?".

## 8. Provenance beside claims

Hashes, signatures, tool versions and timestamps appear next to what they prove, in the technical typeface, shortened with a way to see the full value.

## 9. Status works without colour

Every status has text and an icon. Colour reinforces meaning; it never carries it alone.

## 10. AI is a suggestion, inside a workflow

AI never acts on its own. It proposes mappings or answers with exact citations; the owner approves or rejects each one. The provider is off by default and asks for consent per request.

## 11. Consequential actions are explicit

Revocations show exactly what will change, for whom, and what guardrails apply. Destructive actions use danger styling, never gold, and require a dry run and typed confirmation where they touch a tenant.

## 12. Architectural components

Thin borders, modest radii (4–10px), restrained shadows only on floating layers, fast functional motion (100–220ms) that respects reduced motion.

## 13. Accessibility is part of the design

Keyboard navigation, visible focus, semantic landmarks and headings, labelled inputs, WCAG AA contrast, usable at 200% zoom, no hover-only interactions.

## 14. Desktop first, responsive always

The working environment is desktop. At 390px nothing overflows horizontally, tables become structured lists, and primary actions stay visible.

## 15. Real data shapes before polish

Pressure-test screens with the fictional Harbourline Dental Group demo: long control titles, many runs, gaps, exceptions and stale rulings. Never with real tenant data.

## 16. No future navigation

Only show destinations whose features exist.

## 17. Signature moments

Extra care goes to the Docket (a control with its drift history and stale ruling), the ledger verification result, the writ summary and the access-review workspace.

## The final rule

Adjudicator never chooses between looking good and being technically honest. When in doubt, be honest.
