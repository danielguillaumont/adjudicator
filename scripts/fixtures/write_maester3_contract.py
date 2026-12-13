"""Write the Maester 3.0 contract fixture (fictional).

The shape follows Maester's own converter at tag 3.0.0 (commit c176c66, 2026-11-30):
``powershell/internal/report/ConvertTo-MtMaesterResult.ps1`` (row and run fields, schema
2.1) and ``powershell/internal/engine/Get-MtPesterRowAnnotation.ps1`` (families with
``ParentId``/``InstanceId``, ``NotRun`` rows with a ``ReasonCode``, ``NotApplicable``
skips). Values are fictional: the Harbourline Dental Group (fictional) tenant.

    python scripts/fixtures/write_maester3_contract.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "fixtures" / "contract" / "maester" / "v3.0" / "TestResults-contract.json"
TENANT = "d5ffead2-0555-4abc-b5f0-734ccd124d13"
DOMAIN = "harbourline.example"


def row(
    index: int,
    test_id: str,
    title: str,
    result: str,
    detail: str,
    *,
    parent: str | None = None,
    reason: str | None = None,
    severity: str = "High",
    block: str = "Maester/Entra",
) -> dict[str, Any]:
    family = parent or test_id
    return {
        "Index": index,
        "Id": test_id,
        "Title": title,
        "Name": f"{test_id}: {title}",
        "HelpUrl": f"https://maester.dev/docs/tests/{family}",
        "Severity": severity,
        "Tag": ["Maester", "Security", "All", family],
        "Result": result,
        "ScriptBlock": "\n        Test-MtFixture | Should -Be $true\n    ",
        "ScriptBlockFile": f"/maester-tests/entra/Test.{family}.Tests.ps1",
        "ErrorRecord": [],
        "Block": block,
        "Product": None,
        "Duration": "00:00:00.412",
        "ResultDetail": None
        if result == "NotRun"
        else {
            "TestTitle": title,
            "TestDescription": f"{title} (fictional fixture).",
            "TestResult": detail,
            "TestSkipped": "NotSupported" if result == "Skipped" else None,
            "SkippedReason": detail if result == "Skipped" else None,
            "TestInvestigate": result == "Investigate",
            "Severity": severity,
            "Service": "Graph",
        },
        "Source": "Maester",
        "Suite": None,
        "Format": "Pester",
        "ReasonCode": reason,
        "ReasonDetail": None,
        "ParentId": parent,
        "InstanceId": test_id if parent else None,
        "Parameters": None,
        "Diagnostics": [],
        "Package": None,
    }


def main() -> None:
    legacy = "User should be blocked from using legacy authentication"
    rows = [
        row(
            1,
            "MT.1005",
            "All Conditional Access policies exclude a break-glass account or group.",
            "Passed",
            "Well done.",
        ),
        row(
            2,
            "MT.1007",
            "At least one Conditional Access policy requires MFA for all users.",
            "Failed",
            "No policy requires MFA for all users.",
        ),
        # A family: one row per user, each with ParentId MT.1033 (3.0).
        row(
            3,
            "MT.1033.0",
            f"{legacy} (alex.morgan@{DOMAIN})",
            "Passed",
            f"alex.morgan@{DOMAIN} is blocked.",
            parent="MT.1033",
        ),
        row(
            4,
            "MT.1033.1",
            f"{legacy} (sam.reyes@{DOMAIN})",
            "Failed",
            f"sam.reyes@{DOMAIN} can use legacy authentication.",
            parent="MT.1033",
        ),
        row(
            5,
            "MT.1033.2",
            f"{legacy} (jo.patel@{DOMAIN})",
            "Passed",
            f"jo.patel@{DOMAIN} is blocked.",
            parent="MT.1033",
        ),
        # A family instance the run didn't select: NotRun, never counted.
        row(
            6,
            "MT.1033.3",
            f"{legacy} (kim.lee@{DOMAIN})",
            "NotRun",
            "",
            parent="MT.1033",
            reason="DeselectedAtRuntime",
        ),
        row(
            7,
            "MT.1012",
            "At least one Conditional Access policy blocks high-risk sign-ins.",
            "Skipped",
            "This test does not apply to this tenant.",
            reason="NotApplicable",
        ),
        row(
            8,
            "MT.1039",
            "Exchange Online is reachable.",
            "Error",
            "The request timed out.",
            reason="TestError",
            block="Maester/Exchange",
        ),
        row(
            9,
            "MT.1032",
            "Limited number of Global Admins are assigned.",
            "Investigate",
            "Five Global Admins; review them.",
        ),
        row(
            10,
            "MT.1050",
            "Apps with high-privilege permissions have owners.",
            "NotRun",
            "",
            reason="NotSelected",
        ),
    ]
    counts = {
        r: sum(1 for x in rows if x["Result"] == r)
        for r in ("Failed", "Passed", "Error", "Investigate", "Skipped", "NotRun")
    }
    document = {
        "Result": "Failed",
        "FailedCount": counts["Failed"],
        "PassedCount": counts["Passed"],
        "ErrorCount": counts["Error"],
        "InvestigateCount": counts["Investigate"],
        "SkippedCount": counts["Skipped"],
        "NotRunCount": counts["NotRun"],
        "TotalCount": len(rows),
        "ExecutedAt": "2026-12-01T06:05:10.000Z",
        "TotalDuration": "00:00:41",
        "UserDuration": "00:00:39",
        "DiscoveryDuration": "00:00:02",
        "FrameworkDuration": "00:00:01",
        "TenantId": TENANT,
        "TenantName": "Harbourline Dental Group (fictional)",
        "TenantLogos": None,
        "Account": f"collector@{DOMAIN}",
        "CurrentVersion": "3.0.0",
        "LatestVersion": "3.0.0",
        "SystemInfo": None,
        "PowerShellInfo": None,
        "LoadedModules": [],
        "InvokeCommand": "Invoke-Maester",
        "MgContext": None,
        "ConnectionSummary": [],
        "PesterConfig": None,
        "MaesterConfig": None,
        "SchemaVersion": "2.1",
        "CatalogVersion": "3.0.0",
        "TenantContext": None,
        "Taxonomy": None,
        "RunMetadata": None,
        "Selection": {
            "BuiltIn": "All",
            "UnknownIds": [],
            "Superseded": [],
            "IncludeTag": [],
            "ExcludeTag": [],
            "DryRun": False,
        },
        "Frameworks": [],
        "Tests": rows,
        "Blocks": [],
        "EndOfJson": "EndOfJson",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
