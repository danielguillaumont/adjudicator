"""Pin verify.html's Content-Security-Policy to the hashes of its inline script and style.

    python scripts/writ/pin_verify_html_csp.py          rewrite the policy
    python scripts/writ/pin_verify_html_csp.py --check  fail if it is out of date

The page then runs with no 'unsafe-inline', both inside writs and on the site.
"""

from __future__ import annotations

import base64
import hashlib
import re
import sys
from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / "apps/api/adjudicator/writ_verify.html"
META = re.compile(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">')


def digest(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def policy(page: str) -> str:
    script = re.search(r"<script>(.*?)</script>", page, re.S)
    style = re.search(r"<style>(.*?)</style>", page, re.S)
    if not script or not style or ' style="' in page:
        raise SystemExit("verify.html needs exactly one inline <script>, one <style>, no style=.")
    return (
        f"default-src 'none'; script-src {digest(script.group(1))}; "
        f"style-src {digest(style.group(1))}; img-src data:; form-action 'none'; base-uri 'none'"
    )


def main() -> int:
    page = PAGE.read_text(encoding="utf-8")
    want = f'<meta http-equiv="Content-Security-Policy" content="{policy(page)}">'
    if len(META.findall(page)) != 1:
        raise SystemExit("verify.html must have exactly one CSP meta tag.")
    if "--check" in sys.argv:
        if want not in page:
            print("verify.html's CSP is out of date: run scripts/writ/pin_verify_html_csp.py")
            return 1
        return 0
    PAGE.write_text(META.sub(want, page), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
