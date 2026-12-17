r"""Assemble the GitHub Pages site (_pages/adjudicator/).

It holds the explainer, the read-only demo and the sample writ.

Inputs, all from this checkout:
  site/                         the explainer and sample-writ templates ({{placeholders}})
  _measure.json                 numbers from scripts/site/measure.py (nothing typed in)
  apps/web/.next-demo/          the demo's static export (node scripts/site/build_demo.mjs)
  docs/brand, docs/screenshots, docs/excommunicado.gif, docs/sample-writ
  apps/web/node_modules/@fontsource*   the self-hosted fonts and their OFL licences

Every HTML page gets a strict Content-Security-Policy meta tag. The demo's inline
bootstrap scripts (from Next.js) are allowed by their SHA-256 hashes, nothing else.

    PowerShell:  apps\api\.venv\Scripts\python scripts\site\build_site.py `
                     --measurements _measure.json
    bash:        apps/api/.venv/bin/python scripts/site/build_site.py \
                     --measurements _measure.json

--no-demo builds without the demo (for a quick look at the explainer).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
WEB = ROOT / "apps" / "web"
DOCS = ROOT / "docs"
MARKER = ".adjudicator-site"

SITE_URL = "https://danielguillaumont.github.io/adjudicator/"
BASE_PATH = "/adjudicator/"
REPO_URL = "https://github.com/danielguillaumont/adjudicator"

# The explainer and the sample writ page: no inline script or style at all.
SITE_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'"
)
# The demo (a Next.js static export): its inline bootstrap scripts by hash. React sets
# some style attributes, which need 'unsafe-inline' for styles (not scripts).
DEMO_CSP = (
    "default-src 'none'; script-src 'self' {hashes}; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; manifest-src 'self'; "
    "base-uri 'none'; form-action 'none'"
)

FONTS = [
    (
        "@fontsource/cormorant-garamond",
        ["cormorant-garamond-latin-500-normal.woff2", "cormorant-garamond-latin-600-normal.woff2"],
        "Cormorant Garamond",
    ),
    ("@fontsource-variable/geist", ["geist-latin-wght-normal.woff2"], "Geist"),
    ("@fontsource-variable/geist-mono", ["geist-mono-latin-wght-normal.woff2"], "Geist Mono"),
]

SHOTS = {
    "docket-drift.png": DOCS / "screenshots" / "docket-drift.png",
    "portfolio.png": DOCS / "screenshots" / "portfolio.png",
    "conditional-access.png": DOCS / "screenshots" / "conditional-access.png",
    "excommunicado.gif": DOCS / "excommunicado.gif",
    "excommunicado-verified.png": DOCS / "screenshots" / "release-v1.1" / "06-verified.png",
}


def fill(template: str, values: dict[str, str]) -> str:
    def sub(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise SystemExit(f"No value for {{{{{key}}}}}")
        return values[key]

    return re.sub(r"\{\{(\w+)\}\}", sub, template)


def commit() -> str:
    result = subprocess.run(  # noqa: S603 - git rev-parse, fixed arguments
        [shutil.which("git") or "git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def fresh_dir(out: Path) -> None:
    if out.exists():
        if not (out / MARKER).is_file():
            raise SystemExit(
                f"{out} exists and wasn't made by this script; "
                "remove it yourself or pick another --out."
            )
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / MARKER).write_text("built by scripts/site/build_site.py\n", encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")


def copy_assets(out: Path) -> None:
    shutil.copytree(SITE / "assets", out / "assets")
    fonts = out / "assets" / "fonts"
    fonts.mkdir()
    licences = [
        "Fonts used on this site, self-hosted. Each is under the SIL Open Font License 1.1.",
        "",
    ]
    for package, files, name in FONTS:
        source = WEB / "node_modules" / package
        if not source.is_dir():
            raise SystemExit(f"Missing {package}: run `npm ci` in apps/web first.")
        for file in files:
            shutil.copy2(source / "files" / file, fonts / file)
        slug = package.split("/")[-1]
        shutil.copy2(source / "LICENSE", fonts / f"OFL-{slug}.txt")
        licences.append(f"- {name}: OFL-{slug}.txt")
    (fonts / "LICENSES.txt").write_text("\n".join(licences) + "\n", encoding="utf-8")
    brand = out / "assets" / "brand"
    brand.mkdir()
    for path in sorted((DOCS / "brand").iterdir()):
        if path.suffix in {".svg", ".png", ".ico"}:
            shutil.copy2(path, brand / path.name)
    shots = out / "assets" / "shots"
    shots.mkdir()
    for name, path in SHOTS.items():
        shutil.copy2(path, shots / name)


def tree(sha: str, path: str) -> str:
    return f"{REPO_URL}/tree/{sha}/{path}"


def blob(sha: str, path: str) -> str:
    return f"{REPO_URL}/blob/{sha}/{path}"


def stat(value: Any, label: str, source: str, href: str) -> str:
    shown = f"{value:,}" if isinstance(value, int) else (value if value is not None else "—")
    note = "" if value is not None else " (not measured in this build)"
    return (
        "      <li>"
        f'<span class="stat-value">{html.escape(str(shown))}</span>'
        f'<span class="stat-label">{html.escape(label + note)}</span>'
        f'<a class="stat-source" href="{html.escape(href)}">Source: {html.escape(source)}</a>'
        "</li>"
    )


def measurements_html(m: dict[str, Any], sha: str) -> str:
    writ = m["writ"]
    controls = m["controls"]
    cards = [
        stat(
            m["apiTests"],
            "API tests (pytest), on SQLite and PostgreSQL in CI",
            "apps/api/tests",
            tree(sha, "apps/api/tests"),
        ),
        stat(
            m["e2eTests"],
            "end-to-end tests in a real browser, with axe accessibility checks",
            "apps/web/e2e",
            tree(sha, "apps/web/e2e"),
        ),
        stat(m["webUnitTests"], "web unit tests", "apps/web/tests", tree(sha, "apps/web/tests")),
        stat(
            m["pester"],
            "collector tests (Pester) on Windows PowerShell 5.1",
            "collectors/tests",
            tree(sha, "collectors/tests"),
        ),
        stat(
            controls["total"],
            f"framework controls catalogued across {len(controls['frameworks'])} frameworks",
            "catalogs/",
            tree(sha, "catalogs"),
        ),
        stat(
            writ["ms"],
            "milliseconds to verify the sample writ end to end: "
            f"{writ['files']} files and {writ['entries']} signed ledger entries",
            "docs/sample-writ",
            tree(sha, "docs/sample-writ"),
        ),
        stat(
            m["demoResponses"],
            "API responses recorded from the real API for the live demo",
            "e2e/record-demo.spec.ts",
            blob(sha, "apps/web/e2e/record-demo.spec.ts"),
        ),
    ]
    return "\n".join(cards)


def framework_rows(m: dict[str, Any]) -> str:
    licence = {
        "nist-csf-2": "Full text (public domain)",
        "cisa-scuba": "Full text (CC0)",
    }
    rows = []
    for f in sorted(m["controls"]["frameworks"], key=lambda f: (not f["fullText"], f["name"])):
        ships = (
            licence.get(f["key"], "IDs and short neutral titles only")
            if f["fullText"]
            else "IDs and short neutral titles only"
        )
        rows.append(
            f"        <tr><td>{html.escape(f['name'])}</td>"
            f'<td class="num">{f["controls"]}</td><td>{html.escape(ships)}</td></tr>'
        )
    return "\n".join(rows)


def human_size(n: int) -> str:
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def build_pages(out: Path, m: dict[str, Any], sha: str) -> None:
    common = {
        "csp": SITE_CSP,
        "siteUrl": SITE_URL,
        "repoUrl": REPO_URL,
        "basePath": BASE_PATH,
    }
    index = fill(
        (SITE / "index.html").read_text(encoding="utf-8"),
        {
            **common,
            "version": html.escape(m["version"]),
            "releaseUrl": f"{REPO_URL}/releases",
            "commitUrl": f"{REPO_URL}/commit/{sha}",
            "commitShort": sha[:7],
            "measurements": measurements_html(m, sha),
            "frameworkRows": framework_rows(m),
        },
    )
    (out / "index.html").write_text(index, encoding="utf-8")
    (out / "404.html").write_text(
        fill((SITE / "404.html").read_text(encoding="utf-8"), common), encoding="utf-8"
    )

    writ = m["writ"]
    target = out / "sample-writ"
    target.mkdir()
    archive = DOCS / "sample-writ" / writ["archive"]
    shutil.copy2(archive, target / archive.name)
    shutil.copy2(DOCS / "sample-writ" / "summary.html", target / "summary.html")
    page = fill(
        (SITE / "sample-writ" / "index.html").read_text(encoding="utf-8"),
        {
            **common,
            "archive": html.escape(archive.name),
            "archiveSize": human_size(archive.stat().st_size),
            "keyId": html.escape(writ["keyId"]),
            "files": str(writ["files"]),
            "entries": str(writ["entries"]),
            "verifyMs": str(writ["ms"]),
            "verifyOutput": html.escape(writ["output"]),
        },
    )
    (target / "index.html").write_text(page, encoding="utf-8")

    # The in-browser verifier: the same file that goes in every writ as verify.html.
    verifier = out / "verify"
    verifier.mkdir()
    shutil.copy2(ROOT / "apps/api/adjudicator/writ_verify.html", verifier / "index.html")


class InlineScripts(HTMLParser):
    """Collects the exact text of every inline <script> (any case), for CSP hashes.

    Script content is raw text to the parser, so what it collects is exactly what the
    browser hashes.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.bodies: list[str] = []
        self._current: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and not any(name == "src" for name, _ in attrs):
            self._current = []

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._current.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._current is not None:
            self.bodies.append("".join(self._current))
            self._current = None


def inline_scripts(text: str) -> list[str]:
    parser = InlineScripts()
    parser.feed(text)
    parser.close()
    return parser.bodies


def flatten_segments(target: Path) -> None:
    """Next 16's export writes prefetch segments as folders (dockets/__next.dockets/__PAGE__.txt),
    but its client asks for one dotted file (dockets/__next.dockets.__PAGE__.txt). Add the
    dotted copies so navigation doesn't 404 on a static host."""
    for path in list(target.rglob("*.txt")):
        parts = path.relative_to(target).parts
        first = next((i for i, part in enumerate(parts[:-1]) if part.startswith("__next.")), None)
        if first is None:
            continue
        flat = target.joinpath(*parts[:first], ".".join(parts[first:]))
        if not flat.exists():
            shutil.copy2(path, flat)


def add_demo(out: Path, export: Path) -> int:
    """Copy the demo's static export and give every page a CSP that hashes its inline scripts."""
    if not (export / "index.html").is_file():
        raise SystemExit(
            f"No demo export in {export}: run `node scripts/site/build_demo.mjs` first."
        )
    if not (export / "demo-data" / "index.json").is_file():
        raise SystemExit(
            "The demo export has no recorded data (demo-data/index.json): record it first."
        )
    target = out / "demo"
    shutil.copytree(export, target)
    flatten_segments(target)
    pages = 0
    for page in target.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        hashes = sorted(
            {
                "'sha256-"
                + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode()
                + "'"
                for body in inline_scripts(text)
                if body
            }
        )
        policy = DEMO_CSP.format(hashes=" ".join(hashes))
        meta = f'<meta http-equiv="Content-Security-Policy" content="{policy}"/>'
        # The policy goes straight after the charset, before any script.
        head = '<head><meta charSet="utf-8"/>'
        if head not in text:
            raise SystemExit(
                f"{page} doesn't start its <head> with the charset; can't place the CSP safely."
            )
        text = text.replace(head, f'{head}{meta}<meta name="referrer" content="no-referrer"/>', 1)
        page.write_text(text, encoding="utf-8")
        pages += 1
    return pages


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--measurements", type=Path, required=True)
    # Served from _pages/ in tests, so the site sits at /adjudicator/ as on GitHub Pages.
    parser.add_argument("--out", type=Path, default=ROOT / "_pages" / "adjudicator")
    parser.add_argument("--demo-export", type=Path, default=WEB / ".next-demo")
    parser.add_argument("--no-demo", action="store_true")
    args = parser.parse_args()

    m = json.loads(args.measurements.read_text(encoding="utf-8"))
    sha = commit()
    fresh_dir(args.out)
    copy_assets(args.out)
    build_pages(args.out, m, sha)
    pages = 0 if args.no_demo else add_demo(args.out, args.demo_export)
    print(f"Built {args.out} (v{m['version']}, commit {sha[:7]}, {pages} demo pages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
