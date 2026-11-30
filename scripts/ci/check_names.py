"""Fail if the old product name appears outside its allowed places.

Allowed: docs/archive/, the README "Origins" section, the website footer's
"Origins:" line, CHANGELOG history, the
build plan and operating rules, ADRs and the progress log (which explain the
rename), and this script. Run from anywhere: ``python scripts/ci/check_names.py``.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OLD_NAME = "contin" + "ental"  # split so this file does not need special-casing
ALLOWED_PREFIXES = ("docs/archive/", "docs/adr/")
ALLOWED_FILES = {
    "BUILD_PLAN.md",
    "CLAUDE.md",
    "CHANGELOG.md",
    "docs/progress.md",
    "scripts/ci/check_names.py",
}


def readme_violations(text: str) -> list[int]:
    """Line numbers mentioning the old name outside the '## Origins' section."""
    bad: list[int] = []
    in_origins = False
    for number, line in enumerate(text.splitlines(), start=1):
        if line.startswith("## "):
            in_origins = line.strip().lower() == "## origins"
        if OLD_NAME in line.lower() and not in_origins:
            bad.append(number)
    return bad


def main() -> int:
    result = subprocess.run(
        ["git", "grep", "-I", "-i", "-n", OLD_NAME, "--", "."],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    problems: list[str] = []
    for line in result.stdout.splitlines():
        path = line.split(":", 1)[0]
        if path in ALLOWED_FILES or path.startswith(ALLOWED_PREFIXES) or path == "README.md":
            continue
        # The website footer's origin story, on its "Origins:" line only.
        if path == "site/index.html" and "Origins: The " in line:
            continue
        problems.append(line)
    readme = ROOT / "README.md"
    if readme.exists():
        problems += [
            f"README.md:{n}: outside ## Origins"
            for n in readme_violations(readme.read_text("utf-8"))
        ]
    if problems:
        print(f"Found the old product name outside the allowlist ({len(problems)}):")
        for problem in problems:
            print(f"  {re.sub(r'\s+', ' ', problem)[:160]}")
        return 1
    print("Name check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
