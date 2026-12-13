"""Write a fictional Maester 2.1 multi-tenant report (Merge-MtMaesterResult shape).

Merge-MtMaesterResult (maester365/maester, MIT) wraps one result per tenant in
{"Tenants": [...], "CurrentVersion", "LatestVersion", "EndOfJson"}. This builds one from
the 2.1 contract fixture plus a second fictional tenant. All values are fictional.

Usage: python scripts/fixtures/write_maester_merged_contract.py
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "fixtures" / "contract" / "maester" / "v2.1" / "TestResults-contract.json"
OUT = ROOT / "fixtures" / "contract" / "maester" / "v2.1" / "MultiTenantReport-contract.json"

SECOND = {
    "TenantId": "3c9e1f47-8b2d-4e6a-9f05-7d1a2b4c6e80",
    "TenantName": "Larchmont Legal LLP (fictional)",
    "Account": "it-admin@larchmont.example",
}
# The second tenant enforces MFA but hasn't fixed the Exchange connection.
SECOND_RESULTS = {"MT.1007": "Passed", "MT.1039": "Error"}


def main() -> None:
    first = json.loads(SOURCE.read_text(encoding="utf-8-sig"))
    second = copy.deepcopy(first)
    second.update(SECOND)
    second["ExecutedAt"] = "2026-10-02T06:21:47Z"
    for test in second["Tests"]:
        if test.get("Id") in SECOND_RESULTS:
            test["Result"] = SECOND_RESULTS[test["Id"]]
    second["FailedCount"] = sum(1 for t in second["Tests"] if t.get("Result") == "Failed")
    second["PassedCount"] = sum(1 for t in second["Tests"] if t.get("Result") == "Passed")
    merged = {
        "Tenants": [first, second],
        "CurrentVersion": first["CurrentVersion"],
        "LatestVersion": first["LatestVersion"],
        "EndOfJson": "EndOfJson",
    }
    OUT.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
