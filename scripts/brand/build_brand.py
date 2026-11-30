r"""Generate Adjudicator's brand SVGs in docs/brand/ (original artwork, no third-party imagery).

The mark is a wax seal pressed with three chain links: the signed, hash-chained ledger.
The Excommunicado sub-mark is the same seal, cut through the middle link. The wordmark
is "ADJUDICATOR" in Cormorant Garamond SemiBold (SIL OFL 1.1, the app's display serif),
converted to outlines so it renders the same everywhere.

Run from the repository root after `npm ci` in apps/web (the font comes from there):

    PowerShell:
        py -3.12 -m venv .brandenv
        .\.brandenv\Scripts\pip install -r scripts\brand\requirements.txt
        .\.brandenv\Scripts\python scripts\brand\build_brand.py
    bash:
        python3 -m venv .brandenv && .brandenv/bin/pip install -r scripts/brand/requirements.txt
        .brandenv/bin/python scripts/brand/build_brand.py

Then render the PNGs (social preview, favicons): `node scripts/brand/render_brand.mjs`.
"""

from __future__ import annotations

import math
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "brand"
WEB_PUBLIC = ROOT / "apps" / "web" / "public" / "brand"  # the app's sidebar mark
WEB_APP = ROOT / "apps" / "web" / "src" / "app"  # icon.svg (Next metadata icon)
FONT = (
    ROOT
    / "apps/web/node_modules/@fontsource/cormorant-garamond/files"
    / "cormorant-garamond-latin-600-normal.woff2"
)

# Palette (apps/web/src/app/globals.css).
GOLD = "#b89a5b"
GOLD_DEEP = "#8c713d"
EMBOSS = "#2a2316"
TEXT_DARK_BG = "#f1eee7"
TEXT_LIGHT_BG = "#26231e"

SIZE = 96
C = SIZE / 2


def _f(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def wax_edge(radius: float = 44.0) -> str:
    """A closed, gently irregular wax-seal outline (deterministic)."""
    points = []
    for i in range(180):
        t = 2 * math.pi * i / 180
        r = (
            radius
            + 1.1 * math.sin(4 * t + 1.0)
            + 0.8 * math.sin(9 * t + 0.4)
            + 0.55 * math.sin(13 * t + 2.1)
            + 0.3 * math.sin(22 * t)
        )
        points.append((C + r * math.cos(t), C + r * math.sin(t)))
    head, *rest = points
    return f"M{_f(head[0])} {_f(head[1])}" + "".join(f"L{_f(x)} {_f(y)}" for x, y in rest) + "Z"


def stadium(cx: float, cy: float, length: float, width: float, angle: float) -> str:
    """A rounded link (stadium) centred on (cx, cy), rotated by angle degrees."""
    half = (length - width) / 2
    r = width / 2
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)  # along the link
    nx, ny = -uy, ux  # across it

    def p(along: float, across: float) -> tuple[float, float]:
        return cx + ux * along + nx * across, cy + uy * along + ny * across

    x1, y1 = p(-half, -r)
    x2, y2 = p(half, -r)
    x3, y3 = p(half, r)
    x4, y4 = p(-half, r)
    return (
        f"M{_f(x1)} {_f(y1)}L{_f(x2)} {_f(y2)}"
        f"A{_f(r)} {_f(r)} 0 0 1 {_f(x3)} {_f(y3)}"
        f"L{_f(x4)} {_f(y4)}"
        f"A{_f(r)} {_f(r)} 0 0 1 {_f(x1)} {_f(y1)}Z"
    )


# Three links along the rising diagonal; the middle one sits across the other two.
STEP = 13.2
LINKS = [
    stadium(C - STEP, C + STEP, 27, 13, -45),
    stadium(C, C, 25, 10.5, -45),
    stadium(C + STEP, C - STEP, 27, 13, -45),
]


def _impression(stroke: str, link_width: float) -> str:
    """The pressed detail: an inner rim, a ring of ledger ticks and the chain."""
    ticks = []
    for i in range(36):
        t = 2 * math.pi * i / 36
        r1, r2 = 36.2, 38.6
        ticks.append(
            f"M{_f(C + r1 * math.cos(t))} {_f(C + r1 * math.sin(t))}"
            f"L{_f(C + r2 * math.cos(t))} {_f(C + r2 * math.sin(t))}"
        )
    return (
        f'<circle cx="{_f(C)}" cy="{_f(C)}" r="33.5" fill="none" '
        f'stroke="{stroke}" stroke-width="1.6"/>'
        f'<path d="{"".join(ticks)}" fill="none" stroke="{stroke}" '
        'stroke-width="1.3" stroke-linecap="round"/>'
        + "".join(
            f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{link_width}"/>'
            for d in LINKS
        )
    )


def seal(title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" '
        'role="img" aria-labelledby="t">'
        f'<title id="t">{title}</title>'
        f'<path d="{wax_edge()}" fill="{GOLD}"/>'
        f'<path d="{wax_edge(41.2)}" fill="none" stroke="{GOLD_DEEP}" '
        'stroke-width="1.2" opacity=".8"/>'
        f"{_impression(EMBOSS, 4.2)}"
        "</svg>\n"
    )


def seal_mono(title: str, simplified: bool = False) -> str:
    """One colour (currentColor): the impression is cut out of the wax."""
    detail = (
        "".join(f'<path d="{d}" fill="none" stroke="#000" stroke-width="6"/>' for d in LINKS)
        if simplified
        else _impression("#000", 4.2)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" '
        'role="img" aria-labelledby="t">'
        f'<title id="t">{title}</title>'
        '<defs><mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="96" height="96">'
        f'<rect width="{SIZE}" height="{SIZE}" fill="#fff"/>{detail}</mask></defs>'
        f'<path d="{wax_edge()}" fill="currentColor" mask="url(#m)"/>'
        "</svg>\n"
    )


def seal_cut(title: str) -> str:
    """Excommunicado: the seal split across the middle link, the halves pulled apart."""
    gap = 2.6  # each half moves this far along the chain
    # The cut runs along the falling diagonal (top-left to bottom-right), across the chain.
    upper = "M0 0L96 0L96 96Z"  # right of the cut (towards the upper link)
    lower = "M0 0L0 96L96 96Z"
    d = gap / math.sqrt(2)
    body = (
        f'<path d="{wax_edge()}" fill="{GOLD}"/>'
        f'<path d="{wax_edge(41.2)}" fill="none" stroke="{GOLD_DEEP}" '
        'stroke-width="1.2" opacity=".8"/>'
        f"{_impression(EMBOSS, 4.2)}"
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -4 104 104" '
        'role="img" aria-labelledby="t">'
        f'<title id="t">{title}</title>'
        f'<defs><clipPath id="a"><path d="{upper}"/></clipPath>'
        f'<clipPath id="b"><path d="{lower}"/></clipPath></defs>'
        f'<g clip-path="url(#a)" transform="translate({_f(d)} {_f(-d)})">{body}</g>'
        f'<g clip-path="url(#b)" transform="translate({_f(-d)} {_f(d)})">{body}</g>'
        "</svg>\n"
    )


def wordmark_paths(text: str = "ADJUDICATOR", tracking: float = 0.08) -> tuple[str, float, float]:
    """The outlined word: (path data, width, height) in font units scaled to cap height 100."""
    font = TTFont(FONT)
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm
    cap = font["OS/2"].sCapHeight or 0.65 * upm
    scale = 100 / cap
    pen = SVGPathPen(glyphs)
    x = 0.0
    names = [cmap[ord(ch)] for ch in text]
    for i, name in enumerate(names):
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x, 100)))
        x += glyphs[name].width * scale
        if i < len(names) - 1:
            x += tracking * upm * scale
    return pen.getCommands(), x, 100.0


def wordmark(color: str) -> str:
    d, width, height = wordmark_paths()
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -4 {_f(width)} {_f(height + 8)}" '
        'role="img" aria-labelledby="t">'
        f'<title id="t">Adjudicator</title><path d="{d}" fill="{color}"/></svg>\n'
    )


def lockup(color: str) -> str:
    """Mark and wordmark side by side (README header, site hero)."""
    d, width, _ = wordmark_paths()
    mark_h = 150
    gap = 44
    text_scale = 0.62
    total_w = mark_h + gap + width * text_scale
    ty = (mark_h - 100 * text_scale) / 2
    inner = seal("").split(">", 1)[1].rsplit("</svg>", 1)[0].replace('<title id="t"></title>', "")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_f(total_w)} {mark_h}" '
        'role="img" aria-labelledby="t">'
        f'<title id="t">Adjudicator</title>'
        f'<g transform="scale({_f(mark_h / SIZE)})">{inner}</g>'
        f'<path d="{d}" fill="{color}" '
        f'transform="translate({_f(mark_h + gap)} {_f(ty)}) scale({text_scale})"/>'
        "</svg>\n"
    )


def main() -> int:
    if not FONT.is_file():
        print(f"Missing {FONT.relative_to(ROOT)}: run `npm ci` in apps/web first.")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        "mark.svg": seal("Adjudicator seal"),
        "mark-mono.svg": seal_mono("Adjudicator seal"),
        "excommunicado.svg": seal_cut("Excommunicado (access reviews) seal, cut through"),
        "favicon.svg": seal_mono("Adjudicator", simplified=True).replace(
            'fill="currentColor"', f'fill="{GOLD}"'
        ),
        "wordmark-light.svg": wordmark(TEXT_DARK_BG),
        "wordmark-dark.svg": wordmark(TEXT_LIGHT_BG),
        "lockup-light.svg": lockup(TEXT_DARK_BG),
        "lockup-dark.svg": lockup(TEXT_LIGHT_BG),
    }
    for name, svg in files.items():
        (OUT / name).write_text(svg, encoding="utf-8", newline="\n")
        print(f"Wrote docs/brand/{name} ({len(svg):,} bytes)")
    WEB_PUBLIC.mkdir(parents=True, exist_ok=True)
    for name in ("mark.svg", "excommunicado.svg"):
        (WEB_PUBLIC / name).write_text(files[name], encoding="utf-8", newline="\n")
    (WEB_APP / "icon.svg").write_text(files["favicon.svg"], encoding="utf-8", newline="\n")
    print("Copied the mark to apps/web/public/brand/ and the favicon to apps/web/src/app/icon.svg")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
