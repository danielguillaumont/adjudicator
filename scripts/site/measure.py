r"""Measure the numbers the website shows ("Measured, not claimed"), from the repository itself.

Every value comes from running or counting something in this checkout; nothing is typed in.
Writes JSON for scripts/site/build_site.py. Run from the repository root with the API's
Python (it needs pytest, PyYAML and cryptography) after `npm ci` in apps/web:

    PowerShell:  apps\api\.venv\Scripts\python scripts\site\measure.py --out _measure.json
    bash:        apps/api/.venv/bin/python scripts/site/measure.py --out _measure.json

--skip-tests counts nothing that needs a test run (quick local previews); the site then
shows those numbers as "not measured in this build" rather than guessing.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "apps" / "api"
WEB = ROOT / "apps" / "web"
WRIT_DIR = ROOT / "docs" / "sample-writ"
NPX = shutil.which("npx") or "npx"
NPM = shutil.which("npm") or "npm"


def run(cmd: list[str], cwd: Path) -> str:
    result = subprocess.run(  # noqa: S603 - fixed argument lists
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.stdout + result.stderr


def count_pytest() -> int:
    out = run([sys.executable, "-m", "pytest", "--collect-only", "-q"], API)
    match = re.search(r"(\d+) tests? collected", out)
    if not match:
        raise SystemExit(f"Couldn't count the API tests:\n{out[-2000:]}")
    return int(match.group(1))


def count_web_unit() -> int:
    out = run([NPM, "test", "--silent"], WEB)
    # node --test prints "<info sign> tests 82" (spec reporter) or "# tests 82" (TAP).
    match = re.search(r"^\S+ tests (\d+)\s*$", out, re.MULTILINE)
    failed = re.search(r"^\S+ fail (\d+)\s*$", out, re.MULTILINE)
    if not match or (failed and failed.group(1) != "0"):
        raise SystemExit(f"The web unit tests didn't pass:\n{out[-2000:]}")
    return int(match.group(1))


def count_e2e() -> int:
    out = run([NPX, "playwright", "test", "--list", "--project=e2e"], WEB)
    match = re.search(r"Total: (\d+) tests?", out)
    if not match:
        raise SystemExit(f"Couldn't list the end-to-end tests:\n{out[-2000:]}")
    return int(match.group(1))


def count_pester() -> int:
    pattern = re.compile(r"^\s*It\s+['\"]", re.MULTILINE)
    return sum(
        len(pattern.findall(p.read_text(encoding="utf-8")))
        for p in (ROOT / "collectors" / "tests").glob("*.Tests.ps1")
    )


def count_controls() -> dict[str, Any]:
    frameworks = []
    for path in sorted((ROOT / "catalogs").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        frameworks.append(
            {
                "key": data["key"],
                "name": data["name"],
                "controls": len(data["controls"]),
                "fullText": bool(data["text_included"]),
            }
        )
    return {"total": sum(f["controls"] for f in frameworks), "frameworks": frameworks}


def time_writ_verify(runs: int = 5) -> dict[str, Any]:
    """Run the sample writ's own verify.py (as an auditor would) and time it."""
    archive = next(WRIT_DIR.glob("writ-*.zip"))
    key_id = re.search(
        r"--key-id ([0-9a-f]{16})", (WRIT_DIR / "README.md").read_text(encoding="utf-8")
    )
    if not key_id:
        raise SystemExit("docs/sample-writ/README.md doesn't name the public key ID.")
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as z:
            (Path(tmp) / "verify.py").write_bytes(z.read("verify.py"))
        timings, output = [], ""
        for _ in range(runs):
            start = time.perf_counter()
            result = subprocess.run(  # noqa: S603 - the writ's own verify.py
                [
                    sys.executable,
                    "-I",
                    str(Path(tmp) / "verify.py"),
                    str(archive),
                    "--key-id",
                    key_id.group(1),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            timings.append(time.perf_counter() - start)
            output = (result.stdout + result.stderr).strip()
            if result.returncode != 0:
                raise SystemExit(f"The sample writ failed verification:\n{output}")
    files = re.search(r"(\d+) files match", output)
    proven = re.search(r"(\d+) signed ledger entries are proven", output)
    chain = re.search(r"ledger entries (\d+) to (\d+)", output)  # adjudicator-writ/1
    return {
        "ms": round(statistics.median(timings) * 1000),
        "files": int(files.group(1)) if files else None,
        "entries": (
            int(proven.group(1))
            if proven
            else int(chain.group(2)) - int(chain.group(1)) + 1
            if chain
            else None
        ),
        "keyId": key_id.group(1),
        "output": output,
        "archive": archive.name,
    }


def count_demo_responses() -> int | None:
    index = WEB / "public" / "demo-data" / "index.json"
    if not index.is_file():
        return None
    return len(json.loads(index.read_text(encoding="utf-8"))["entries"])


def version() -> str:
    match = re.search(
        r'^__version__ = "([^"]+)"',
        (API / "adjudicator" / "__init__.py").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if not match:
        raise SystemExit("No __version__ in apps/api/adjudicator/__init__.py")
    return match.group(1)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args()
    data: dict[str, Any] = {
        "version": version(),
        "controls": count_controls(),
        "writ": time_writ_verify(),
        "pester": count_pester(),
        "demoResponses": count_demo_responses(),
        "apiTests": None if args.skip_tests else count_pytest(),
        "webUnitTests": None if args.skip_tests else count_web_unit(),
        "e2eTests": None if args.skip_tests else count_e2e(),
    }
    args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in data.items() if k != "writ"}, indent=2))
    print(f"Sample writ verified in {data['writ']['ms']} ms (median of 5)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
