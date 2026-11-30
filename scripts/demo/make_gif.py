r"""Build docs/demo.gif from the identity-verified screenshots of the fictional demo.

Run `npm run screenshots` (from apps/web) first, then:

    PowerShell:
        py -3.12 -m venv .gifenv
        .\.gifenv\Scripts\pip install -r scripts\demo\requirements.txt
        .\.gifenv\Scripts\python scripts\demo\make_gif.py
    bash:
        python3 -m venv .gifenv && .gifenv/bin/pip install -r scripts/demo/requirements.txt
        .gifenv/bin/python scripts/demo/make_gif.py

Pillow is needed only here, so it isn't an API dependency.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "screenshots"
OUT = ROOT / "docs" / "demo.gif"

WIDTH = 960
CAPTION_HEIGHT = 56
BACKGROUND = (17, 17, 16)  # design-system canvas
TEXT = (237, 233, 226)
GOLD = (201, 162, 90)
FRAME_MS = 3200

FRAMES: list[tuple[str, str]] = [
    ("overview.png", "Overview: posture by framework, collection gaps and recent drift."),
    (
        "docket-drift.png",
        "2 Oct 2026: MFA has been off since 1 Oct. PR.AA-03 is Failing; its ruling is stale.",
    ),
    ("runs.png", "Runs: exactly what changed between one run and the next."),
    ("ledger.png", "Ledger (evidence history): every record hash-linked and signed."),
    ("writs.png", "Writs (evidence packs): one signed zip per framework and period."),
    ("writ-summary.png", "The writ's report. Auditors verify the zip offline with verify.py."),
]


def frame(path: Path, caption: str, step: int, font: ImageFont.ImageFont) -> Image.Image:
    shot = Image.open(path).convert("RGB")
    height = round(shot.height * WIDTH / shot.width)
    shot = shot.resize((WIDTH, height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (WIDTH, height + CAPTION_HEIGHT), BACKGROUND)
    canvas.paste(shot, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.line([(0, height), (WIDTH, height)], fill=GOLD, width=2)
    y = height + (CAPTION_HEIGHT - 18) // 2
    draw.text((20, y), f"{step}/{len(FRAMES)}", fill=GOLD, font=font)
    draw.text((64, y), caption, fill=TEXT, font=font)
    return canvas


def main() -> int:
    missing = [name for name, _ in FRAMES if not (SHOTS / name).is_file()]
    if missing:
        print(f"Missing screenshots: {', '.join(missing)}. Run `npm run screenshots` first.")
        return 1
    font = ImageFont.load_default(size=17)
    frames = [
        frame(SHOTS / name, caption, i, font).quantize(colors=128, method=Image.Quantize.MEDIANCUT)
        for i, (name, caption) in enumerate(FRAMES, start=1)
    ]
    frames[0].save(
        OUT,
        save_all=True,
        append_images=frames[1:],
        duration=FRAME_MS,
        loop=0,
        optimize=True,
    )
    print(f"Wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes, {len(frames)} frames).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
