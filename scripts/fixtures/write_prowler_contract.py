"""Write the fictional Prowler 5.x JSON-OCSF contract fixture for Harbourline.

The record shape follows Prowler's own writer (prowler/lib/outputs/ocsf/ocsf.py,
Apache-2.0): OCSF Detection Finding with metadata.event_code, status_code, status,
status_detail, unmapped.compliance and cloud.account/org. All values are fictional.

Usage: python scripts/fixtures/write_prowler_contract.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "fixtures" / "contract" / "prowler" / "v5.56" / "prowler-output-harbourline.ocsf.json"
TENANT = "d5ffead2-0555-4abc-b5f0-734ccd124d13"
DOMAIN = "harbourline.example"
TIME = "2026-11-29T08:00:00.000000Z"
EPOCH = 1795939200

# (check id, title, service, severity, CIS 7.0 refs, [(status, muted, resource, detail)])
CHECKS = [
    (
        "entra_admin_users_cloud_only",
        "Admin accounts are cloud-only",
        "entra",
        "High",
        ["1.1.1"],
        [
            ("PASS", False, "admin-01", "User admin-01@harbourline.example is cloud-only."),
            ("PASS", False, "admin-02", "User admin-02@harbourline.example is cloud-only."),
            (
                "PASS",
                False,
                "breakglass-01",
                "User breakglass-01@harbourline.example is cloud-only.",
            ),
        ],
    ),
    (
        "admincenter_users_between_two_and_four_global_admins",
        "Between two and four Global Administrators",
        "admincenter",
        "High",
        ["1.1.3"],
        [("FAIL", False, "Global Administrator", "There are 6 Global Administrators.")],
    ),
    (
        "admincenter_groups_not_public_visibility",
        "Microsoft 365 groups are not public",
        "admincenter",
        "Medium",
        ["1.2.1"],
        [
            ("PASS", False, "Front Desk", "Group Front Desk is private."),
            (
                "FAIL",
                False,
                "Clinic Social",
                "Group Clinic Social is public (owner ops-lead@harbourline.example).",
            ),
        ],
    ),
    (
        "defender_antiphishing_policy_configured",
        "Anti-phishing policy is configured",
        "defender",
        "Medium",
        [],
        [("MANUAL", False, "Default", "Review the anti-phishing policy by hand.")],
    ),
    (
        "admincenter_external_calendar_sharing_disabled",
        "External calendar sharing is disabled",
        "admincenter",
        "Low",
        ["1.3.3"],
        [("FAIL", True, "Default Sharing Policy", "External calendar sharing is enabled.")],
    ),
]


def finding(check: tuple, row: tuple, index: int) -> dict:
    check_id, title, service, severity, cis, _ = check
    status, muted, resource, detail = row
    return {
        "message": detail,
        "metadata": {
            "event_code": check_id,
            "product": {
                "name": "Prowler",
                "uid": "prowler",
                "vendor_name": "Prowler",
                "version": "5.56.0",
            },
            "profiles": ["cloud", "datetime"],
            "tenant_uid": TENANT,
            "version": "1.5.0",
        },
        "severity_id": {"Low": 2, "Medium": 3, "High": 4}[severity],
        "severity": severity,
        "status": "Suppressed" if muted else "New",
        "status_code": status,
        "status_detail": detail,
        "status_id": 3 if muted else 1,
        "unmapped": {
            "related_url": "",
            "categories": [],
            "compliance": {"CIS-7.0": cis} if cis else {},
            "scan_id": "0198d6a0-0000-7000-8000-00000000c0de",
            "provider_uid": DOMAIN,
            "provider": "m365",
        },
        "activity_name": "Create",
        "activity_id": 1,
        "finding_info": {
            "created_time": EPOCH,
            "created_time_dt": TIME,
            "desc": f"{title} (fictional fixture).",
            "title": title,
            "uid": f"prowler-m365-{check_id}-{DOMAIN}-{index}",
            "name": resource,
            "types": [],
        },
        "resources": [
            {
                "labels": [],
                "name": resource,
                "type": "M365Resource",
                "uid": f"{service}/{resource}",
                "group": {"name": service},
                "region": "global",
                "data": {"details": "", "metadata": {}},
            }
        ],
        "category_name": "Findings",
        "category_uid": 2,
        "class_name": "Detection Finding",
        "class_uid": 2004,
        "cloud": {
            "account": {
                "name": DOMAIN,
                "type": "M365 Tenant",
                "type_id": 99,
                "uid": DOMAIN,
                "labels": [],
            },
            "org": {"name": "Harbourline Dental Group (fictional)", "uid": TENANT},
            "provider": "m365",
            "region": "global",
        },
        "remediation": {
            "desc": f"Fix: {title.lower()}.",
            "references": [f"https://docs.prowler.com/checks/m365/{check_id}"],
        },
        "risk_details": "",
        "time": EPOCH,
        "time_dt": TIME,
        "type_uid": 200401,
        "type_name": "Detection Finding: Create",
    }


def main() -> None:
    records = [finding(check, row, i) for check in CHECKS for i, row in enumerate(check[5])]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(records)} findings to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
