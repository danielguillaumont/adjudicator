r"""Build the demo GIFs from screenshots of the fictional demo.

- docs/demo.gif (v1.0): run `npm run screenshots` (from apps/web) first.
- docs/excommunicado.gif (v1.1, `--release v1.1`): run `npm run release-gif` first.

Then:

    PowerShell:
        py -3.12 -m venv .gifenv
        .\.gifenv\Scripts\pip install -r scripts\demo\requirements.txt
        .\.gifenv\Scripts\python scripts\demo\make_gif.py [--release v1.1]
    bash:
        python3 -m venv .gifenv && .gifenv/bin/pip install -r scripts/demo/requirements.txt
        .gifenv/bin/python scripts/demo/make_gif.py [--release v1.1]

Pillow is needed only here, so it isn't an API dependency.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "screenshots"
OUT = ROOT / "docs" / "demo.gif"
RELEASE_SHOTS = SHOTS / "release-v1.1"
RELEASE_OUT = ROOT / "docs" / "excommunicado.gif"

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


# v1.1: one access review, from the new Global Admin alert to a verified revocation.
RELEASE_FRAMES: list[tuple[str, str]] = [
    (
        "01-alert.png",
        "27 Nov: a new Global Administrator since the last access review. Alerts flag it.",
    ),
    ("02-coverage.png", "Campaigns (access reviews) show the same gap in coverage."),
    ("03-new-review.png", "Start an access review of every privileged role."),
    ("04-revoke.png", "Revoke, with a justification. Every decision goes into the ledger."),
    (
        "05-pending.png",
        "Completed. Adjudicator writes the revocation script; it never runs it by default.",
    ),
    ("06-verified.png", "4 Dec: the next identity snapshot shows both roles gone. Verified."),
    ("07-ledger.png", "The ledger (evidence history) records each verification, signed."),
]


def frame(
    path: Path, caption: str, step: int, total: int, font: ImageFont.ImageFont
) -> Image.Image:
    shot = Image.open(path).convert("RGB")
    height = round(shot.height * WIDTH / shot.width)
    shot = shot.resize((WIDTH, height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (WIDTH, height + CAPTION_HEIGHT), BACKGROUND)
    canvas.paste(shot, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.line([(0, height), (WIDTH, height)], fill=GOLD, width=2)
    y = height + (CAPTION_HEIGHT - 18) // 2
    draw.text((20, y), f"{step}/{total}", fill=GOLD, font=font)
    draw.text((64, y), caption, fill=TEXT, font=font)
    return canvas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a demo GIF from screenshots.")
    parser.add_argument("--release", choices=["v1.0", "v1.1"], default="v1.0")
    args = parser.parse_args(argv)
    if args.release == "v1.1":
        shots, out, spec, how = RELEASE_SHOTS, RELEASE_OUT, RELEASE_FRAMES, "npm run release-gif"
    else:
        shots, out, spec, how = SHOTS, OUT, FRAMES, "npm run screenshots"
    missing = [name for name, _ in spec if not (shots / name).is_file()]
    if missing:
        print(f"Missing screenshots: {', '.join(missing)}. Run `{how}` first.")
        return 1
    font = ImageFont.load_default(size=17)
    frames = [
        frame(shots / name, caption, i, len(spec), font).quantize(
            colors=128, method=Image.Quantize.MEDIANCUT
        )
        for i, (name, caption) in enumerate(spec, start=1)
    ]
    frames[0].save(
        out,
        save_all=True,
        append_images=frames[1:],
        duration=FRAME_MS,
        loop=0,
        optimize=True,
    )
    print(f"Wrote {out.relative_to(ROOT)} ({out.stat().st_size:,} bytes, {len(frames)} frames).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
