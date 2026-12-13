"""Write fictional Microsoft TCM collections for the Harbourline story.

Shapes follow Microsoft Graph v1.0 (/admin/configurationManagement): configurationMonitor,
configurationBaseline (resources with displayName, resourceType, properties),
configurationMonitoringResult and configurationDrift (checked on Microsoft Learn,
2026-12-13). All IDs and values are fictional; GUIDs are UUIDv5 in a fixture namespace.

Writes fixtures/harbourline-tcm/tcm-day-NNN.json (raw collections, as `adj collect tcm`
saves them) and recording-day-032.json (the Graph responses behind day 32, replayed by the
collector tests).

Usage: python scripts/fixtures/write_tcm_fixtures.py
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "fixtures" / "harbourline-tcm"
TENANT = "d5ffead2-0555-4abc-b5f0-734ccd124d13"
NS = uuid.UUID("6f1c2a52-5d1e-4c1b-9a7e-1e7c0a2b3c4d")
DAY1 = datetime(2026, 9, 1, tzinfo=UTC)
COLLECT_HOUR = 6
DAYS = (30, 32, 34, 52, 70, 88)


def gid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


def at(day: int, hour: int = COLLECT_HOUR, minute: int = 30) -> datetime:
    return DAY1 + timedelta(days=day - 1, hours=hour, minutes=minute)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


IDENTITY = gid("monitor:identity")
EXCHANGE = gid("monitor:exchange")
CA_MFA = {
    "displayName": "Require MFA for all users",
    "resourceType": "microsoft.entra.conditionalaccesspolicy",
    "properties": {
        "DisplayName": "Require MFA for all users",
        "State": "Enabled",
        "Ensure": "Present",
    },
}
CA_LEGACY = {
    "displayName": "Block legacy authentication",
    "resourceType": "microsoft.entra.conditionalaccesspolicy",
    "properties": {
        "DisplayName": "Block legacy authentication",
        "State": "Enabled",
        "ExcludeGroups": [],
        "Ensure": "Present",
    },
}
AUTH_METHODS = {
    "displayName": "Authentication methods policy",
    "resourceType": "microsoft.entra.authenticationmethodpolicy",
    "properties": {"Id": "authenticationMethodsPolicy", "RegistrationEnforcement": "enabled"},
}
DOMAIN = {
    "displayName": "Accepted domain",
    "resourceType": "microsoft.exchange.accepteddomain",
    "properties": {
        "Identity": "harbourline.example",
        "DomainType": "Authoritative",
        "Ensure": "Present",
    },
}


def monitor(uid: str, name: str, resources: list[dict], *, changed_day: int | None = None) -> dict:
    created = at(20, 14, 0)
    return {
        "id": uid,
        "displayName": name,
        "description": f"{name} (fictional)",
        "status": "active",
        "mode": "monitorOnly",
        "monitorRunFrequencyInHours": 6,
        "tenantId": TENANT,
        "createdDateTime": iso(created),
        "lastModifiedDateTime": iso(at(changed_day, 15, 0) if changed_day else created),
        "inactivationReason": None,
        "parameters": {},
        "baseline": {
            "id": gid(f"baseline:{uid}"),
            "displayName": f"{name} baseline",
            "description": "Fictional baseline for the Harbourline demo.",
            "parameters": [],
            "resources": resources,
        },
    }


def drift(key: str, uid: str, resource: dict, first_day: int, status: str, props: list) -> dict:
    return {
        "id": gid(f"drift:{key}"),
        "monitorId": uid,
        "tenantId": TENANT,
        "resourceType": resource["resourceType"],
        "baselineResourceDisplayName": resource["displayName"],
        "firstReportedDateTime": iso(at(first_day, 0, 4)),
        "status": status,
        "resourceInstanceIdentifier": {"DisplayName": resource["displayName"]},
        "driftedProperties": props,
    }


MFA_OFF = [{"propertyName": "State", "currentValue": "Disabled", "desiredValue": "Enabled"}]
LEGACY_EXCLUDED = [
    {
        "propertyName": "ExcludeGroups",
        "currentValue": "Break-glass accounts (fictional)",
        "desiredValue": "",
    }
]


def collection(day: int) -> dict:
    legacy = copy.deepcopy(CA_LEGACY)
    identity_changed = None
    if day >= 70:
        # The owner accepted the break-glass exclusion into the baseline on day 70.
        legacy["properties"]["ExcludeGroups"] = ["Break-glass accounts (fictional)"]
        identity_changed = 70
    monitors = [
        monitor(
            IDENTITY,
            "Identity baseline",
            [CA_MFA, legacy, AUTH_METHODS],
            changed_day=identity_changed,
        ),
        monitor(EXCHANGE, "Exchange baseline", [DOMAIN]),
    ]
    drifts = []
    if 31 <= day <= 33:
        drifts.append(drift("mfa-off", IDENTITY, CA_MFA, 31, "active", MFA_OFF))
    if 34 <= day <= 63:  # fixed on day 34; Microsoft deletes it 30 days later
        drifts.append(drift("mfa-off", IDENTITY, CA_MFA, 31, "fixed", MFA_OFF))
    if 52 <= day < 70:  # a baseline change on day 70 wipes this monitor's drifts
        drifts.append(drift("legacy-excluded", IDENTITY, CA_LEGACY, 52, "active", LEGACY_EXCLUDED))
    results = []
    for offset in range(4):
        started = at(day, COLLECT_HOUR - 6 * offset, 0)
        for uid in (IDENTITY, EXCHANGE):
            count = sum(1 for d in drifts if d["monitorId"] == uid and d["status"] == "active")
            results.append(
                {
                    "id": gid(f"result:{uid}:{day}:{offset}"),
                    "monitorId": uid,
                    "tenantId": TENANT,
                    "runInitiationDateTime": iso(started),
                    "runCompletionDateTime": iso(started + timedelta(minutes=1)),
                    "runStatus": "successful",
                    "driftsCount": count,
                }
            )
    return {
        "schema": "adjudicator.tcm-raw/1",
        "collector": "graph-tcm/1",
        "tenantId": TENANT,
        "takenAt": at(day).isoformat().replace("+00:00", "Z"),
        "monitors": monitors,
        "monitoringResults": results,
        "drifts": drifts,
        "missing": [],
    }


def recording(raw: dict) -> dict:
    """The Graph responses `adj collect tcm` would receive for ``raw``."""
    base = "/v1.0/admin/configurationManagement"
    select = (
        "id,monitorId,tenantId,resourceType,baselineResourceDisplayName,firstReportedDateTime,"
        "status,resourceInstanceIdentifier,driftedProperties"
    )
    responses = {
        f"{base}/configurationMonitors": {
            "status": 200,
            "body": {
                "value": [{k: v for k, v in m.items() if k != "baseline"} for m in raw["monitors"]]
            },
        },
        f"{base}/configurationMonitoringResults": {
            "status": 200,
            "body": {"value": raw["monitoringResults"]},
        },
        f"{base}/configurationDrifts?$select={select}": {
            "status": 200,
            "body": {"value": raw["drifts"]},
        },
    }
    for m in raw["monitors"]:
        responses[f"{base}/configurationMonitors/{m['id']}/baseline"] = {
            "status": 200,
            "body": m["baseline"],
        }
    return {
        "schema": "adjudicator.graph-recording.v1",
        "takenAt": raw["takenAt"],
        "responses": responses,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for day in DAYS:
        raw = collection(day)
        (OUT / f"tcm-day-{day:03d}.json").write_text(
            json.dumps(raw, indent=1) + "\n", encoding="utf-8"
        )
        if day == 32:
            (OUT / "recording-day-032.json").write_text(
                json.dumps(recording(raw), indent=1) + "\n", encoding="utf-8"
            )
    print(f"Wrote {len(DAYS)} TCM collections and one Graph recording to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
