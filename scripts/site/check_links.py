r"""Check every internal link and anchor in the built site (_pages/adjudicator/).

Standard library only.

Follows href, src and srcset in every HTML page, including the demo's. A link is internal
when it is relative or starts with the site's base path (/adjudicator/). It must resolve
to a file (a folder means its index.html), and a #fragment must match an id or name in the
target page. External links are listed with --external but not fetched.

    PowerShell:  python scripts\site\check_links.py _pages\adjudicator
    bash:        python3 scripts/site/check_links.py _pages/adjudicator
"""

from __future__ import annotations

import argparse
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

BASE_PATH = "/adjudicator/"


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v for k, v in attrs if v is not None}
        for key in ("id", "name") if tag in {"a"} else ("id",):
            if key in values:
                self.ids.add(values[key])
        if tag in {"a", "link", "area"} and "href" in values:
            if tag == "link" and values.get("rel", "") in {
                "canonical",
                "preconnect",
                "dns-prefetch",
            }:
                return
            self.links.append(values["href"])
        if tag in {"img", "script", "source", "iframe", "audio", "video"} and "src" in values:
            self.links.append(values["src"])
        if "srcset" in values:
            self.links.extend(
                part.strip().split(" ")[0] for part in values["srcset"].split(",") if part.strip()
            )


def parse(path: Path, cache: dict[Path, Page]) -> Page:
    if path not in cache:
        page = Page()
        page.feed(path.read_text(encoding="utf-8", errors="replace"))
        cache[path] = page
    return cache[path]


def resolve(root: Path, page: Path, link: str) -> tuple[Path | None, str]:
    parts = urlsplit(link)
    if parts.scheme or parts.netloc:
        return None, ""
    if not parts.path:
        return page, parts.fragment
    if parts.path.startswith("/"):
        if not parts.path.startswith(BASE_PATH):
            return root / "__outside_base_path__", parts.fragment
        target = root / unquote(parts.path[len(BASE_PATH) :])
    else:
        target = page.parent / unquote(parts.path)
    if parts.path.endswith("/") or target.is_dir():
        target = target / "index.html"
    return target.resolve(), parts.fragment


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("site", type=Path)
    parser.add_argument(
        "--external", action="store_true", help="also list external links (not fetched)"
    )
    args = parser.parse_args()
    root = args.site.resolve()
    cache: dict[Path, Page] = {}
    problems: list[str] = []
    external: set[str] = set()
    checked = 0
    for page_path in sorted(root.rglob("*.html")):
        page = parse(page_path, cache)
        for link in page.links:
            if link.startswith(("mailto:", "data:", "javascript:")):
                if link.startswith("javascript:"):
                    problems.append(f"{page_path.relative_to(root)}: javascript: link {link}")
                continue
            target, fragment = resolve(root, page_path, link)
            if target is None:
                external.add(link)
                continue
            checked += 1
            where = page_path.relative_to(root)
            if not str(target).startswith(str(root)) or not target.is_file():
                problems.append(f"{where}: broken link {link}")
                continue
            if fragment and target.suffix == ".html" and fragment not in parse(target, cache).ids:
                problems.append(f"{where}: no #{fragment} in {target.relative_to(root)} ({link})")
    if args.external:
        print("External links (not fetched):")
        for link in sorted(external):
            print(f"  {link}")
    for problem in problems:
        print(problem)
    print(f"Checked {checked} internal links in {len(cache)} pages: {len(problems)} problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
