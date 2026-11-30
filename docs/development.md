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

## Conventions

- Business logic lives in pure modules (no FastAPI imports) under `apps/api/adjudicator/`.
- Unit tests make no network calls. Integration tests may use only localhost services and the fake AI provider.
- Pin every dependency exactly.
- Fictional data only: tenant "Harbourline Dental Group (fictional)", domain `harbourline.example`, IPs from the documentation ranges (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`, `2001:db8::/32`).
