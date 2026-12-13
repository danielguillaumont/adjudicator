"""Write tampered copies of a writ, for comparing verify.html with verify.py.

    python scripts/writ/tamper_cases.py WRIT.zip OUT_DIR

Writes OUT_DIR/<case>.zip for each case and OUT_DIR/cases.json listing them. None of
these is re-signed, so each must fail (except "untouched"); the point is that both
verifiers fail it with the same message.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path


def _read(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def cases(files: dict[str, bytes]) -> dict[str, bytes]:
    manifest = json.loads(files["manifest.json"])
    edited = dict(manifest, generatedBy="someone else")
    first_entry = files["ledger/entries.jsonl"].replace(b'"seq":1,', b'"seq":2,', 1)
    return {
        "untouched": _zip(files),
        "edited-summary": _zip({**files, "summary.html": files["summary.html"] + b"<!-- -->"}),
        "edited-entries": _zip({**files, "ledger/entries.jsonl": first_entry}),
        "edited-manifest": _zip({**files, "manifest.json": json.dumps(edited).encode()}),
        "extra-file": _zip({**files, "notes.txt": b"added later"}),
        "missing-file": _zip({k: v for k, v in files.items() if k != "controls.json"}),
        "no-manifest": _zip({k: v for k, v in files.items() if k != "manifest.json"}),
    }


def main() -> int:
    source, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    made = cases(_read(source))
    for name, data in made.items():
        (out / f"{name}.zip").write_bytes(data)
    (out / "cases.json").write_text(json.dumps(sorted(made)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
