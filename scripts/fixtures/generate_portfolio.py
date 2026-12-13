"""Generate the two extra fictional demo tenants for the portfolio (v2 M4).

- Larchmont Legal LLP (fictional): a 40-seat law firm on Microsoft 365 Business Premium
  (Entra ID P1, no P2). Maester weekly, then collection stops after day 73 (the operator's
  laptop was retired), so its evidence goes stale. A new Conditional Access policy forgot
  the break-glass exclusion on day 38.
- Ostrander Precision Manufacturing (fictional): a 400-seat manufacturer on Microsoft 365
  E5 (P2). Maester every other day, Prowler weekly and Microsoft TCM. Legacy
  authentication stays allowed all period for shop-floor scanners; an admin MFA policy
  drifted to report-only on day 84 and is still active at the end, so Prowler and Maester
  disagree about admin MFA from then on (a Conflicting control).

Everything is deterministic and fictional: domains under .example, GUIDs from UUIDv5 in a
fixture namespace. Writes fixtures/larchmont/ and fixtures/ostrander/, each with a
story.json in the same shape as fixtures/harbourline/story.json. Run from the repo root:

    python scripts/fixtures/generate_portfolio.py
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate as base

ROOT = Path(__file__).resolve().parents[2]
NS = uuid.UUID("0b6c1f2e-7a43-4d8e-9c51-2f6a8e3d7b90")
START = base.START
DAYS = base.DAYS


def gid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


def day_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(START, datetime.min.time(), tzinfo=UTC) + timedelta(
        days=day - 1, hours=hour, minutes=minute
    )


def write_json(path: Path, data: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def z(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


# ------------------------------------------------------------------ Larchmont

LARCHMONT = {
    "display_name": "Larchmont Legal LLP (fictional)",
    "primary_domain": "larchmont.example",
    # Same GUID as the Maester multi-tenant contract fixture.
    "tenant_guid": "3c9e1f47-8b2d-4e6a-9f05-7d1a2b4c6e80",
    "seats": 40,
    "licence": "Microsoft 365 Business Premium",
}
LARCHMONT_MAESTER_DAYS = tuple(range(3, 74, 7))
LARCHMONT_BREAKGLASS_FROM = 38


def larchmont_outcome(test_id: str, day: int) -> tuple[str, str | None]:
    if test_id in base.P2_REQUIRED:
        return "Skipped", "This test requires a Microsoft Entra ID P2 licence."
    if test_id == "MT.1005" and day >= LARCHMONT_BREAKGLASS_FROM:
        return "Failed", None
    if test_id == "MT.1041":
        return "Failed", None
    return "Passed", None


# ------------------------------------------------------------------ Ostrander

OSTRANDER = {
    "display_name": "Ostrander Precision Manufacturing (fictional)",
    "primary_domain": "ostrander.example",
    "tenant_guid": gid("tenant:ostrander"),
    "seats": 400,
    "licence": "Microsoft 365 E5",
}
OSTRANDER_MAESTER_DAYS = tuple(range(2, DAYS + 1, 2))
OSTRANDER_PROWLER_DAYS = tuple(range(6, DAYS + 1, 7))
OSTRANDER_TCM_DAYS = (60, 75, 89)
OSTRANDER_PRIV_FROM = 40
OSTRANDER_MFA_ROLLOUT_DONE = 48
OSTRANDER_DRIFT_FROM = 84


def ostrander_outcome(test_id: str, day: int) -> tuple[str, str | None]:
    if test_id in {"MT.1009", "MT.1033"}:
        return "Failed", None
    if test_id == "MT.1032" and day >= OSTRANDER_PRIV_FROM:
        return "Investigate", None
    if test_id == "MT.1057":
        return "Failed", None
    return "Passed", None


# (check id, title, service, severity, CIS 7.0 refs, outcome by day)
PROWLER_CHECKS: list[tuple[str, str, str, str, list[str]]] = [
    (
        "entra_legacy_authentication_blocked",
        "Legacy authentication is blocked",
        "entra",
        "High",
        ["5.2.2.3"],
    ),
    ("entra_users_mfa_enabled", "All users have MFA", "entra", "High", ["5.2.2.2"]),
    ("entra_admin_users_mfa_enabled", "Admins have MFA", "entra", "High", ["5.2.2.1"]),
    (
        "admincenter_users_between_two_and_four_global_admins",
        "Between two and four Global Administrators",
        "admincenter",
        "High",
        ["1.1.3"],
    ),
    (
        "entra_pim_global_administrator_approval_required",
        "Global Administrator activation needs approval",
        "entra",
        "Medium",
        ["5.3.4"],
    ),
    (
        "defender_domain_dmarc_records_published",
        "DMARC records are published",
        "defender",
        "Medium",
        ["2.1.10"],
    ),
    (
        "exchange_organization_mailbox_auditing_enabled",
        "Mailbox auditing is on",
        "exchange",
        "Medium",
        ["6.1.1"],
    ),
    (
        "defender_safelinks_policy_enabled",
        "Safe Links policy is enabled",
        "defender",
        "Medium",
        ["2.1.1"],
    ),
]


def prowler_status(check_id: str, day: int) -> tuple[str, bool, str]:
    """(status, muted, detail)."""
    if check_id == "entra_legacy_authentication_blocked":
        return (
            "FAIL",
            False,
            "No Conditional Access policy blocks legacy authentication for all users.",
        )
    if check_id == "entra_users_mfa_enabled":
        if day < OSTRANDER_MFA_ROLLOUT_DONE:
            return "FAIL", False, "37 users are not covered by an MFA Conditional Access policy."
        return "PASS", False, "Every user is covered by an MFA Conditional Access policy."
    if check_id == "entra_admin_users_mfa_enabled" and day >= OSTRANDER_DRIFT_FROM:
        # The admin MFA policy is report-only from day 84 (the TCM drift). Prowler counts
        # only enforced policies; Maester's MT.1006 still passes: a witness disagreement.
        return "FAIL", False, "The admin MFA policy is report-only, not enforced."
    if check_id == "defender_safelinks_policy_enabled":
        return "MANUAL", False, "Review the Safe Links policy by hand."
    return "PASS", False, "Configured as expected."


def prowler_finding(
    check: tuple[str, str, str, str, list[str]], day: int, index: int
) -> dict[str, Any]:
    check_id, title, service, severity, cis = check
    status, muted, detail = prowler_status(check_id, day)
    moment = day_at(day, 8, 15)
    epoch = int(moment.timestamp())
    time_dt = moment.strftime("%Y-%m-%dT%H:%M:%S.000000Z")
    domain = OSTRANDER["primary_domain"]
    tenant = OSTRANDER["tenant_guid"]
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
            "tenant_uid": tenant,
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
            "scan_id": gid(f"prowler-scan:{day}"),
            "provider_uid": domain,
            "provider": "m365",
        },
        "activity_name": "Create",
        "activity_id": 1,
        "finding_info": {
            "created_time": epoch,
            "created_time_dt": time_dt,
            "desc": f"{title} (fictional fixture).",
            "title": title,
            "uid": f"prowler-m365-{check_id}-{domain}-{index}",
            "name": service,
            "types": [],
        },
        "resources": [
            {
                "labels": [],
                "name": service,
                "type": "M365Resource",
                "uid": f"{service}/{check_id}",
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
                "name": domain,
                "type": "M365 Tenant",
                "type_id": 99,
                "uid": domain,
                "labels": [],
            },
            "org": {"name": OSTRANDER["display_name"], "uid": tenant},
            "provider": "m365",
            "region": "global",
        },
        "remediation": {
            "desc": f"Fix: {title.lower()}.",
            "references": [f"https://docs.prowler.com/checks/m365/{check_id}"],
        },
        "risk_details": "",
        "time": epoch,
        "time_dt": time_dt,
        "type_uid": 200401,
        "type_name": "Detection Finding: Create",
    }


def tcm_iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


CA_ADMIN_MFA = {
    "displayName": "Require MFA for administrators",
    "resourceType": "microsoft.entra.conditionalaccesspolicy",
    "properties": {
        "DisplayName": "Require MFA for administrators",
        "State": "Enabled",
        "Ensure": "Present",
    },
}
CA_LEGACY_OFFICE = {
    "displayName": "Block legacy authentication (office staff)",
    "resourceType": "microsoft.entra.conditionalaccesspolicy",
    "properties": {
        "DisplayName": "Block legacy authentication (office staff)",
        "State": "Enabled",
        "Ensure": "Present",
    },
}
AUTH_METHODS = {
    "displayName": "Authentication methods policy",
    "resourceType": "microsoft.entra.authenticationmethodpolicy",
    "properties": {"Id": "authenticationMethodsPolicy", "RegistrationEnforcement": "enabled"},
}
ADMIN_MFA_REPORT_ONLY = [
    {
        "propertyName": "State",
        "currentValue": "EnabledForReportingButNotEnforced",
        "desiredValue": "Enabled",
    }
]


def tcm_collection(day: int) -> dict[str, Any]:
    tenant = OSTRANDER["tenant_guid"]
    uid = gid("ostrander:monitor:identity")
    created = day_at(55, 10)
    monitor = {
        "id": uid,
        "displayName": "Plant identity baseline",
        "description": "Plant identity baseline (fictional)",
        "status": "active",
        "mode": "monitorOnly",
        "monitorRunFrequencyInHours": 6,
        "tenantId": tenant,
        "createdDateTime": tcm_iso(created),
        "lastModifiedDateTime": tcm_iso(created),
        "inactivationReason": None,
        "parameters": {},
        "baseline": {
            "id": gid("ostrander:baseline:identity"),
            "displayName": "Plant identity baseline baseline",
            "description": "Fictional baseline for the Ostrander demo.",
            "parameters": [],
            "resources": [CA_ADMIN_MFA, CA_LEGACY_OFFICE, AUTH_METHODS],
        },
    }
    drifts = []
    if day >= OSTRANDER_DRIFT_FROM:
        drifts.append(
            {
                "id": gid("ostrander:drift:admin-mfa"),
                "monitorId": uid,
                "tenantId": tenant,
                "resourceType": CA_ADMIN_MFA["resourceType"],
                "baselineResourceDisplayName": CA_ADMIN_MFA["displayName"],
                "firstReportedDateTime": tcm_iso(day_at(OSTRANDER_DRIFT_FROM, 0, 4)),
                "status": "active",
                "resourceInstanceIdentifier": {"DisplayName": CA_ADMIN_MFA["displayName"]},
                "driftedProperties": ADMIN_MFA_REPORT_ONLY,
            }
        )
    results = []
    for offset in range(4):
        started = day_at(day, 6 - 6 * offset)
        results.append(
            {
                "id": gid(f"ostrander:result:{day}:{offset}"),
                "monitorId": uid,
                "tenantId": tenant,
                "runInitiationDateTime": tcm_iso(started),
                "runCompletionDateTime": tcm_iso(started + timedelta(minutes=1)),
                "runStatus": "successful",
                "driftsCount": len(drifts),
            }
        )
    return {
        "schema": "adjudicator.tcm-raw/1",
        "collector": "graph-tcm/1",
        "tenantId": tenant,
        "takenAt": z(day_at(day, 6, 30)),
        "monitors": [monitor],
        "monitoringResults": results,
        "drifts": drifts,
        "missing": [],
    }


# ------------------------------------------------------------------ writing


def tenant_block(info: dict[str, Any], ident: base.Identity) -> dict[str, Any]:
    return {
        "display_name": info["display_name"],
        "primary_domain": info["primary_domain"],
        "tenant_guid": info["tenant_guid"],
        "operator": ident.operator,
        "break_glass": [upn for upn, _ in ident.breakglass],
        "seats": info["seats"],
        "licence": info["licence"],
    }


def maester_files(
    out: Path, info: dict[str, Any], seed: int, days: tuple[int, ...], outcome: Any
) -> tuple[base.Identity, list[dict[str, Any]]]:
    rng = random.Random(seed)  # noqa: S311 (deterministic fixtures)
    ident = base.make_identity(rng, info["primary_domain"])
    ident = base.Identity(
        tenant_id=info["tenant_guid"],
        breakglass=ident.breakglass,
        breakglass_group=ident.breakglass_group,
        mfa_policy=ident.mfa_policy,
        legacy_policy=ident.legacy_policy,
        contractor=ident.contractor,
        operator=ident.operator,
    )
    files = []
    for day in days:
        executed, report = base.maester_report(
            rng, ident, day, tenant_name=info["display_name"], outcome=outcome
        )
        rel = f"maester/TestResults-{executed.strftime('%Y-%m-%d-%H%M%S')}.json"
        digest = write_json(out / rel, report)
        files.append(
            {
                "path": rel,
                "tool": "maester",
                "day": day,
                "executed_at": z(executed),
                "sha256": digest,
            }
        )
    return ident, files


def write_larchmont(out: Path) -> dict[str, Any]:
    ident, files = maester_files(
        out, LARCHMONT, 20260902, LARCHMONT_MAESTER_DAYS, larchmont_outcome
    )
    story = {
        "schema": "adjudicator.demo-story/1",
        "tenant": tenant_block(LARCHMONT, ident),
        "period": {
            "start": START.isoformat(),
            "end": (START + timedelta(days=DAYS - 1)).isoformat(),
        },
        "events": [
            {
                "day": LARCHMONT_BREAKGLASS_FROM,
                "what": (
                    "A new Conditional Access policy forgets the break-glass exclusion "
                    "(MT.1005 fails)."
                ),
            },
            {
                "day": LARCHMONT_MAESTER_DAYS[-1],
                "what": "Last Maester run: the operator's laptop is retired and collection stops.",
            },
        ],
        "files": files,
    }
    write_json(out / "story.json", story)
    return story


def write_ostrander(out: Path) -> dict[str, Any]:
    ident, files = maester_files(
        out, OSTRANDER, 20260903, OSTRANDER_MAESTER_DAYS, ostrander_outcome
    )
    for day in OSTRANDER_PROWLER_DAYS:
        records = [prowler_finding(check, day, i) for i, check in enumerate(PROWLER_CHECKS)]
        stamp = day_at(day, 8, 15).strftime("%Y%m%d%H%M%S")
        rel = f"prowler/prowler-output-{OSTRANDER['primary_domain']}-{stamp}.ocsf.json"
        digest = write_json(out / rel, records)
        files.append(
            {
                "path": rel,
                "tool": "prowler",
                "day": day,
                "executed_at": z(day_at(day, 8, 15)),
                "sha256": digest,
            }
        )
    for day in OSTRANDER_TCM_DAYS:
        raw = tcm_collection(day)
        rel = f"tcm/tcm-day-{day:03d}.json"
        digest = write_json(out / rel, raw)
        files.append(
            {
                "path": rel,
                "tool": "tcm",
                "day": day,
                "executed_at": raw["takenAt"],
                "sha256": digest,
            }
        )
    files.sort(key=lambda f: (f["executed_at"], f["tool"]))
    story = {
        "schema": "adjudicator.demo-story/1",
        "tenant": tenant_block(OSTRANDER, ident),
        "period": {
            "start": START.isoformat(),
            "end": (START + timedelta(days=DAYS - 1)).isoformat(),
        },
        "events": [
            {
                "day": 1,
                "what": (
                    "Legacy authentication stays allowed for shop-floor scanners "
                    "(MT.1009, MT.1033 and Prowler fail)."
                ),
            },
            {
                "day": OSTRANDER_PRIV_FROM,
                "what": "A privileged role assignment needs investigating (MT.1032).",
            },
            {
                "day": OSTRANDER_MFA_ROLLOUT_DONE,
                "what": "MFA rollout finishes; Prowler's all-users MFA check passes.",
            },
            {
                "day": OSTRANDER_DRIFT_FROM,
                "what": (
                    "The admin MFA policy drifts to report-only (TCM drift, still active). "
                    "Prowler's admin MFA check fails; Maester's MT.1006 still passes: Conflicting."
                ),
            },
        ],
        "files": files,
    }
    write_json(out / "story.json", story)
    return story


def main() -> int:
    for name, writer in (("larchmont", write_larchmont), ("ostrander", write_ostrander)):
        out = ROOT / "fixtures" / name
        story = writer(out)
        print(f"Wrote {len(story['files'])} files to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
