r"""Refuse to publish a site that carries anything but the fictional demo tenant.

Scans every text file in the built site (_pages/adjudicator/), including the demo's
recorded API responses, for:
  - email addresses outside the fictional or reserved domains (*.example, plus the one
    public address CISA's SCuBA baseline text itself names);
  - *.onmicrosoft.com tenant domains;
  - a tenant other than the demo's fictional tenants (Harbourline Dental Group, Larchmont
    Legal LLP, Ostrander Precision Manufacturing) in the recorded /tenants.

    PowerShell:  python scripts\site\check_fictional.py _pages\adjudicator
    bash:        python3 scripts/site/check_fictional.py _pages/adjudicator
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TENANTS = (
    "Harbourline Dental Group (fictional)",
    "Larchmont Legal LLP (fictional)",
    "Ostrander Precision Manufacturing (fictional)",
)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
ONMICROSOFT = re.compile(r"\b[a-z0-9-]+\.onmicrosoft\.com\b", re.IGNORECASE)
# Named in the CISA SCuBA baseline text (CC0), which ships in full: not a person or a tenant.
PUBLIC_ADDRESSES = {"reports@dmarc.cyber.dhs.gov"}
TEXT = {".html", ".json", ".txt", ".js", ".css", ".svg", ".md"}


def allowed_domain(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    return (
        domain == "example"
        or domain.endswith(".example")
        or domain in {"example.com", "example.org", "example.net"}
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("site", type=Path)
    args = parser.parse_args()
    problems: set[str] = set()
    scanned = 0
    for path in sorted(args.site.rglob("*")):
        if not path.is_file() or path.suffix not in TEXT:
            continue
        scanned += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        where = path.relative_to(args.site)
        for match in EMAIL.finditer(text):
            address = match.group(0)
            # Asset names like "logo@2x.png" aren't addresses.
            if re.search(r"\.(png|jpe?g|svg|webp|gif|js|css|woff2?)$", address, re.IGNORECASE):
                continue
            if address.lower() not in PUBLIC_ADDRESSES and not allowed_domain(match.group(1)):
                problems.add(f"{where}: email outside the fictional domains: {address}")
        for match in ONMICROSOFT.finditer(text):
            problems.add(f"{where}: tenant domain {match.group(0)}")

    index = args.site / "demo" / "demo-data" / "index.json"
    if index.is_file():
        entries = json.loads(index.read_text(encoding="utf-8"))["entries"]
        tenants = json.loads((index.parent / entries["GET /tenants"]).read_text(encoding="utf-8"))[
            "body"
        ]
        names = sorted({t.get("displayName") or t.get("name") for t in tenants})
        if sorted(names) != sorted(TENANTS):
            problems.add(f"demo: tenants should be exactly {list(TENANTS)}, found {names}")

    for problem in sorted(problems):
        print(problem)
    print(f"Scanned {scanned} files: {len(problems)} problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
