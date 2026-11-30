# Development

## Quick start (Docker)

```powershell
# PowerShell
docker compose up --build
$env:ADJ_DEMO = "1"; docker compose up --build   # with fictional demo data
```

```bash
# bash
docker compose up --build
ADJ_DEMO=1 docker compose up --build              # with fictional demo data
```

Open <http://127.0.0.1:3000>. The API is on <http://127.0.0.1:8400> (docs at `/docs`). Everything is published on `127.0.0.1` only; PostgreSQL is not published.

Compose uses its own project name (`adjudicator`) and volumes (`adjudicator_pg`, `adjudicator_data`). To start over with an empty Adjudicator database, remove only those volumes:

```bash
docker compose down
docker volume rm adjudicator_pg adjudicator_data
```

## Manual setup (three terminals)

Needs Python 3.12 and Node 24 (22.6+ works). The API defaults to SQLite at `data/adjudicator.sqlite3`.

### 1. API

```powershell
# PowerShell, from apps/api
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pip install --no-deps -e .
.\.venv\Scripts\adj db upgrade       # migrates, then loads catalogs/ (frameworks, mappings)
.\.venv\Scripts\adj serve            # http://127.0.0.1:8400
```

```bash
# bash, from apps/api
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip install --no-deps -e .
.venv/bin/adj db upgrade             # migrates, then loads catalogs/ (frameworks, mappings)
.venv/bin/adj serve                  # http://127.0.0.1:8400
```

### 2. Web

```powershell
# PowerShell, from apps/web
npm ci
npm run dev                          # http://127.0.0.1:3000
```

```bash
# bash, from apps/web
npm ci
npm run dev
```

If the API runs elsewhere, set `ADJ_API_URL` (PowerShell: `$env:ADJ_API_URL = "http://127.0.0.1:8400"`; bash: `export ADJ_API_URL=http://127.0.0.1:8400`). The web server proxies `/api/*` to it, so the browser only ever talks to `127.0.0.1:3000`.

### Demo data and imports

`adj demo seed --apply` imports the fictional Harbourline fixtures; `adj import scubagear|maester PATH` imports real output. See `docs/importing.md`.

### 3. Optional: PostgreSQL instead of SQLite

Run any local PostgreSQL 17 and set `ADJ_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@127.0.0.1:PORT/DB` in `.env`.

## Local check

Must pass before every push. It mirrors CI.

```powershell
./scripts/check.ps1        # -ApiOnly or -WebOnly to narrow it
```

```bash
./scripts/check.sh         # --api-only or --web-only
```

It runs: the name check, `ruff check`, `ruff format --check`, `mypy adjudicator`, `pytest`, `bandit`, `pip-audit`, then `eslint`, `npm test`, `next build` and `npm audit --omit=dev`.

## End-to-end tests (Playwright)

They start a throwaway API seeded with the fictional demo in a temporary folder (`scripts/e2e/serve_api.py`) and the production web build. Your `data/` folder is never touched. CI runs them in the **End-to-end** job.

```powershell
# PowerShell, from apps/web (once: npx playwright install chromium, or use your installed Chrome)
npm run build
$env:PW_CHANNEL = "chrome"; npm run test:e2e
```

```bash
# bash, from apps/web
npx playwright install chromium
npm run build && npm run test:e2e
```

`ADJ_E2E_PYTHON` overrides the Python used for the API (default: `apps/api/.venv`).

`e2e/screens.spec.ts` opens every screen at desktop (1440 px) and phone (390 px) width. It waits until each screen passes an identity check: the right page, heading and fictional tenant, finished loading, and no error. It then checks for horizontal page scrolling and runs axe-core. Any serious or critical WCAG A/AA violation fails the test. To add a screen, add it to `SCREENS`.

### Screenshots

`npm run screenshots` runs the same screen checks and saves `docs/screenshots/*.png`. Only screens that passed every check are saved. Build first, exactly as for `test:e2e`:

```powershell
# PowerShell, from apps/web
npm run build
$env:PW_CHANNEL = "chrome"; npm run screenshots
```

```bash
# bash, from apps/web
npm run build && npm run screenshots
```

### Demo GIFs

`scripts/demo/make_gif.py` turns screenshots into the README's GIFs. It needs Pillow in its own virtual environment (see the script's header).

- `docs/demo.gif` (v1.0) is built from `npm run screenshots`.
- `docs/excommunicado.gif` (v1.1) is built from `npm run release-gif`. That run drives one access review from the new Global Admin alert to a verified revocation and saves `docs/screenshots/release-v1.1/*.png`. To verify the revocation, it adds a fictional day-95 snapshot to the throwaway e2e database (`scripts/demo/later_snapshot.py`). It is not part of `test:e2e`.

```powershell
# PowerShell, from apps/web
npm run build; npm run release-gif
..\..\.gifenv\Scripts\python ..\..\scripts\demo\make_gif.py --release v1.1
```

```bash
# bash, from apps/web
npm run build && npm run release-gif
../../.gifenv/bin/python ../../scripts/demo/make_gif.py --release v1.1
```

## Website, live demo and brand

The site at <https://danielguillaumont.github.io/adjudicator/> is built and deployed by `.github/workflows/pages.yml`. It has three parts:

- the explainer (`site/`);
- the read-only demo, which is the real web app on recorded, fictional data;
- the sample writ.

Pull requests that touch it get the full build and checks. See [ADR 0016](adr/0016-brand-site-and-static-demo.md) for how the demo works.

To build it locally, run from `apps/web` with the API venv. Recording takes about four minutes. `ADJ_DEMO_NOW` must be the same for the recording and both builds.

```powershell
# PowerShell, from apps/web
$env:ADJ_DEMO_NOW = "2026-11-30T09:00:00Z"
npm run build; $env:PW_CHANNEL = "chrome"; npm run record-demo   # writes public/demo-data/
npm run build:demo                                               # static export in .next-demo/
cd ..\..
apps\api\.venv\Scripts\python scripts\site\measure.py --out _measure.json
apps\api\.venv\Scripts\python scripts\site\build_site.py --measurements _measure.json
python scripts\site\check_links.py _pages\adjudicator
python scripts\site\check_fictional.py _pages\adjudicator
cd apps\web; npm run test:site                                   # axe, console/CSP, same-origin
```

```bash
# bash, from apps/web
export ADJ_DEMO_NOW=2026-11-30T09:00:00Z
npm run build && npm run record-demo && npm run build:demo
cd ../..
apps/api/.venv/bin/python scripts/site/measure.py --out _measure.json
apps/api/.venv/bin/python scripts/site/build_site.py --measurements _measure.json
python3 scripts/site/check_links.py _pages/adjudicator
python3 scripts/site/check_fictional.py _pages/adjudicator
(cd apps/web && npm run test:site)
```

The site is then in `_pages/adjudicator/`. To browse it at the same path as GitHub Pages, run `python -m http.server 4173 --bind 127.0.0.1 --directory _pages` and open <http://127.0.0.1:4173/adjudicator/>. Locally, the API runs on the real clock, so the demo's "as of" time is when you recorded it. CI starts the API's clock at `ADJ_DEMO_NOW` with libfaketime.

The brand assets come from `scripts/brand/`; see the [brand guide](brand/brand.md).

## Conventions

- Business logic lives in pure modules (no FastAPI imports) under `apps/api/adjudicator/`.
- Unit tests make no network calls. Integration tests may use only localhost services and the fake AI provider.
- Pin every dependency exactly.
- Fictional data only: tenant "Harbourline Dental Group (fictional)", domain `harbourline.example`, IPs from the documentation ranges (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`, `2001:db8::/32`).
