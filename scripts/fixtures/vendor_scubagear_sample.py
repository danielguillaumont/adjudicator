"""Trim CISA's ScubaGear sample report (CC0) into a parser contract fixture.

Usage:
    python scripts/fixtures/vendor_scubagear_sample.py SOURCE.json DEST.json

SOURCE is ``PowerShell/ScubaGear/Sample-Reports/ScubaResults_*.json`` from
https://github.com/cisagov/ScubaGear (CC0-1.0). The script keeps ``MetaData``,
``Summary``, ``AnnotatedFailedPolicies`` and every control in ``Results``,
reduces ``Raw`` to its version fields, and replaces the sample tenant's
identifiers with the fictional Harbourline ones. Output is UTF-8 with a BOM,
like ScubaGear's own.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FICTIONAL_TENANT_ID = "6f1c9d4e-2b7a-4c3e-9a51-7d0e8b2f4c61"
FICTIONAL_REPORT_UUID = "0c5e7a12-9d3b-4f6a-8e21-4b9c0d7f3a58"
FICTIONAL_NAME = "Harbourline Dental Group (fictional)"
FICTIONAL_DOMAIN = "harbourline.example"
RAW_KEYS = ("baseline_version", "module_version", "date", "timestamp_zulu", "report_uuid")


def vendor(source: dict[str, object]) -> dict[str, object]:
    meta = dict(source["MetaData"])  # type: ignore[call-overload]
    old_tenant, old_uuid = meta["TenantId"], meta["ReportUUID"]
    old_name, old_domain = meta["DisplayName"], meta["DomainName"]
    meta.update(
        TenantId=FICTIONAL_TENANT_ID,
        DisplayName=FICTIONAL_NAME,
        DomainName=FICTIONAL_DOMAIN,
        ReportUUID=FICTIONAL_REPORT_UUID,
    )
    raw = source["Raw"]
    trimmed = {
        "MetaData": meta,
        "Summary": source["Summary"],
        "AnnotatedFailedPolicies": source["AnnotatedFailedPolicies"],
        "Results": source["Results"],
        "Raw": {key: raw[key] for key in RAW_KEYS if key in raw},  # type: ignore[index, operator]
    }
    text = json.dumps(trimmed, ensure_ascii=False)
    for old, new in (
        (old_tenant, FICTIONAL_TENANT_ID),
        (old_uuid, FICTIONAL_REPORT_UUID),
        (old_domain, FICTIONAL_DOMAIN),
    ):
        text = text.replace(str(old), new)
    text = re.sub(rf"\b{re.escape(str(old_name))}\b", "harbourline", text)
    return json.loads(text)  # type: ignore[no-any-return]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    source = json.loads(Path(argv[0]).read_text(encoding="utf-8-sig"))
    result = vendor(source)
    Path(argv[1]).parent.mkdir(parents=True, exist_ok=True)
    Path(argv[1]).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8-sig", newline="\n"
    )
    print(f"Wrote {argv[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
