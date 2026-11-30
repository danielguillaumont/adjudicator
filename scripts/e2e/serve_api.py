"""Start a throwaway, seeded Adjudicator API for the Playwright end-to-end tests.

Everything lives in a fresh temporary folder (SQLite database, signing key,
artifacts) that is deleted when the server stops. It never touches ./data.
ADJ_E2E_DATABASE_URL swaps in an empty, throwaway database instead of SQLite.
Playwright starts this for you; to run it by hand:

    PowerShell:  apps\\api\\.venv\\Scripts\\python scripts\\e2e\\serve_api.py --port 8499
    bash:        apps/api/.venv/bin/python scripts/e2e/serve_api.py --port 8499
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8499)
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="adjudicator-e2e-"))
    data_dir = workdir / "data"
    os.environ["ADJ_DATA_DIR"] = str(data_dir)
    # ADJ_E2E_DATABASE_URL: an empty, throwaway database to use instead (CI records the
    # read-only demo against PostgreSQL). Default: a SQLite file in the temporary folder.
    os.environ["ADJ_DATABASE_URL"] = os.environ.get("ADJ_E2E_DATABASE_URL") or (
        f"sqlite+pysqlite:///{(data_dir / 'e2e.db').as_posix()}"
    )
    os.environ["ADJ_AI_PROVIDER"] = "disabled"
    try:
        from adjudicator.cli import main as adj

        # The release GIF (e2e/release-gif.spec.ts) adds a later snapshot to this same
        # throwaway database, so tell it where the database is.
        state_file = os.environ.get("ADJ_E2E_STATE_FILE")
        if state_file:
            Path(state_file).write_text(
                json.dumps(
                    {"dataDir": str(data_dir), "databaseUrl": os.environ["ADJ_DATABASE_URL"]}
                ),
                encoding="utf-8",
            )
        for command in (["db", "upgrade"], ["demo", "seed", "--apply"]):
            if adj(command) != 0:
                print(f"adj {' '.join(command)} failed", file=sys.stderr)
                return 1
        return adj(["serve", "--host", "127.0.0.1", "--port", str(args.port)])
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
