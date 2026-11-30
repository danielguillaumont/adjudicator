# ADR 0016: Brand, live site and the read-only demo

- Status: accepted
- Date: 2026-11-30
- Phase: 12B (inserted before Phase 13)

## Context

`BUILD_PLAN.md` puts the README polish and public site work in Phase 15, with the docs site and the threat model. Daniel asked for a new **Phase 12B** before Phase 13, which brings forward:

- a brand kit;
- a public explainer site with a live demo and the sample writ;
- the README overhaul;
- the repository metadata.

Phase 15 keeps the documentation site (mkdocs), `SECURITY.md` and the threat-model work. This ADR records that deviation and the decisions behind the site.

## Decisions

1. **Licence: MIT**, copyright Daniel Guillaumont. `LICENSE` at the root, `license = "MIT"` in `pyproject.toml` and `package.json`.

2. **The brand is original and drawn in code.**
   - The mark is a wax seal pressed with three chain links (the signed, hash-chained ledger). The Excommunicado sub-mark is the same seal cut through.
   - No film imagery or third-party artwork.
   - `scripts/brand/build_brand.py` writes the SVGs. `scripts/brand/render_brand.mjs` renders the PNGs with Playwright's Chromium and writes `favicon.ico` itself (PNG-in-ICO).
   - The wordmark is Cormorant Garamond SemiBold (OFL 1.1) outlined with fontTools.
   - fontTools and brotli are dev-only, in `scripts/brand/requirements.txt`, and pinned.

3. **The site is static, self-contained and strict.**
   - Plain HTML, CSS and two small scripts (the theme toggle). No framework and no CDN; the fonts are self-hosted with their OFL licence files.
   - Every page carries a CSP meta tag. The explainer allows `'self'` only, with no inline script or style.
   - Dark by default, with a light toggle saved in `localStorage` (wrapped in `try`).
   - The "Measured, not claimed" numbers are computed at build time by `scripts/site/measure.py` and link to their sources at the built commit. So is the version in the ticker. Nothing is typed in.

4. **The live demo is the real web app on recorded responses, not a mock.**
   - `ADJ_STATIC_DEMO=1` builds a Next.js static export (`output: "export"`, `basePath: /adjudicator/demo`, `.tsx` pages only, which leaves out the `/api` proxy route).
   - In that build, `apiJson` reads `demo-data/index.json` and the recorded file for each request key (method, path and sorted query). It refuses every write with "Read-only demo — run it locally to try this." The one read-only POST, the access-review preview, is replayed by its canonical JSON body.
   - Every write UI is wrapped in `WriteGate`: a disabled `<fieldset>` with that note. A persistent banner says "Fictional data · read-only demo".
   - The data is **recorded, never hand-written**. `e2e/record-demo.spec.ts` opens every screen of the normal build against a seeded API, also requests every run, control, timeline, ledger page and snapshot pair, and saves each response under the same key the demo looks up. It uses the same `demoKey` function.
   - In CI, the API runs on PostgreSQL and **under libfaketime**, starting at `ADJ_DEMO_NOW` (2026-11-30 09:00 UTC). The static build freezes the browser's clock (`src/lib/clock.ts`) to the same moment. So staleness, due dates and default periods match the recording, and the demo never drifts as real time passes.
   - Views that weren't recorded (a different "View as of" date, say) show a plain "isn't recorded in the read-only demo" message, never broken data.

5. **The demo's CSP hashes Next's inline scripts.**
   - The static export carries inline bootstrap scripts. `scripts/site/build_site.py` adds a CSP meta tag to every exported page that allows exactly those scripts by SHA-256.
   - Styles need `'unsafe-inline'`, because React sets `style` attributes. Scripts never do.
   - `connect-src 'self'` keeps every request on the site's own origin. The site tests fail on any console error, which includes a CSP block, and on any request that leaves the origin.

6. **Next 16 export quirk.** The export writes prefetch segments as folders (`dockets/__next.dockets/__PAGE__.txt`), but the client asks for one dotted file (`dockets/__next.dockets.__PAGE__.txt`). The site build adds the dotted copies. Without them, navigation logs 404s on a static host.

7. **Checks instead of Lighthouse.**
   - Lighthouse needs a network-reachable Chrome service and scores loosely. `apps/web/site-e2e/site.spec.ts` instead runs axe-core with WCAG 2.2 A/AA **and best-practice** rules. It requires zero violations at any impact on the landing page (dark, light and phone width), the sample writ and the demo overview.
   - The same suite checks the keyboard skip link, the absence of horizontal scrolling, and that each demo screen renders from recorded data without errors.
   - `scripts/site/check_links.py` checks every internal link and anchor. `scripts/site/check_fictional.py` refuses to publish any email outside the fictional domains, any `*.onmicrosoft.com` domain, or any tenant other than Harbourline.

8. **Pages deploys from Actions.**
   - `.github/workflows/pages.yml` builds and checks the site on pull requests, and also deploys it on pushes to `main`.
   - Permissions: `contents: read` by default, and `pages: write` with `id-token: write` only for the deploy job.
   - Actions are pinned to full commit SHAs, and checkout uses `persist-credentials: false`.

## Consequences

- The demo is as accurate as the app: a UI change that needs a new API call shows the "not recorded" message until the recorder covers it. The site tests catch that on the main screens.
- `apps/web/public/demo-data/` and `.next-demo/` are build outputs and git-ignored. About 1,300 responses, 13 MB.
- The social preview image must be uploaded by hand: GitHub has no API for it.
