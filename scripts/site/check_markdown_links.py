r"""Check that relative links (and #anchors) in the README and the docs it leads to resolve.

External links are not fetched. Anchors follow GitHub's heading slugs.

    PowerShell:  python scripts\site\check_markdown_links.py
    bash:        python3 scripts/site/check_markdown_links.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    "README.md",
    "docs/features.md",
    "docs/brand/brand.md",
    "docs/sample-writ/README.md",
    "CHANGELOG.md",
]
LINK = re.compile(r"\]\(([^)\s]+)\)|(?:href|src|srcset)=\"([^\"]+)\"")


def slug(heading: str) -> str:
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    found: set[str] = set()
    in_code = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
        match = None if in_code else re.match(r"#{1,6}\s+(.*)", line)
        if match:
            found.add(slug(match.group(1)))
    return found


def main() -> int:
    problems = []
    checked = 0
    for name in FILES:
        page = ROOT / name
        text = re.sub(r"```.*?```", "", page.read_text(encoding="utf-8"), flags=re.DOTALL)
        for match in LINK.finditer(text):
            link = match.group(1) or match.group(2)
            if link.startswith(("http://", "https://", "mailto:")):
                continue
            checked += 1
            path, _, fragment = link.partition("#")
            target = (page.parent / path).resolve() if path else page
            if not target.exists():
                problems.append(f"{name}: broken link {link}")
            elif fragment and target.suffix == ".md" and fragment not in anchors(target):
                problems.append(f"{name}: no #{fragment} in {target.relative_to(ROOT)}")
    for problem in problems:
        print(problem)
    print(
        f"Checked {checked} relative links in {len(FILES)} Markdown files: "
        f"{len(problems)} problems."
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
