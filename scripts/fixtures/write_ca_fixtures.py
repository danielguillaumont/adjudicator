"""Write the fictional Conditional Access collections for Harbourline (v5 M1).

Raw collections in the shape ``adj collect ca`` saves (schema adjudicator.ca-raw/1), built
from Microsoft's documented policy schema. Fictional throughout: object IDs are the
identity fixture's fictional ones, location IPs are documentation ranges (RFC 5737).

The story (fixtures/harbourline/story.json, day 31): "Require MFA for all users" is
switched off on 1 October and back on on 4 October.

    python scripts/fixtures/write_ca_fixtures.py
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "fixtures" / "harbourline-ca"
TENANT = "d5ffead2-0555-4abc-b5f0-734ccd124d13"
NS = uuid.UUID("6f1f8f7e-3b8c-4a52-9a43-0c1a3c3b5a10")  # fictional namespace for policy IDs

BREAK_GLASS_GROUP = "65e471e0-d6c9-4003-ac43-16dfc8663eb4"
FINANCE = "ce5c962a-86d4-5f3b-8d6e-ebcd98886f92"
BREAK_GLASS_USERS = ["895a456c-ad7f-4846-b9ed-461e8184ca63", "518f47a5-985c-4482-8a85-21704f0d50d2"]
GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"
PRIVILEGED_ROLE_ADMIN = "e8611ab8-c189-46e8-94e1-60213ab1f814"
SECURITY_ADMIN = "194ae4cb-b126-40b2-bd5b-6091b380977d"
CANADA = str(uuid.uuid5(NS, "location:canada"))
HEAD_OFFICE = str(uuid.uuid5(NS, "location:head-office"))


def pid(name: str) -> str:
    return str(uuid.uuid5(NS, f"policy:{name}"))


def policy(name: str, *, state: str = "enabled", **conditions: Any) -> dict[str, Any]:
    grant = conditions.pop("grant", None)
    session = conditions.pop("session", None)
    users = conditions.pop("users")
    base = {
        "applications": {
            "includeApplications": ["All"],
            "excludeApplications": [],
            "includeUserActions": [],
        },
        "clientAppTypes": ["all"],
        "signInRiskLevels": [],
        "userRiskLevels": [],
        "platforms": None,
        "locations": None,
        "users": {
            "includeUsers": [],
            "excludeUsers": [],
            "includeGroups": [],
            "excludeGroups": [],
            "includeRoles": [],
            "excludeRoles": [],
            **users,
        },
    }
    base.update(conditions)
    return {
        "id": pid(name),
        "displayName": name,
        "createdDateTime": "2025-02-03T10:00:00Z",
        "modifiedDateTime": "2026-06-12T14:20:00Z",
        "state": state,
        "conditions": base,
        "grantControls": grant,
        "sessionControls": session,
    }


def mfa(operator: str = "OR") -> dict[str, Any]:
    return {
        "operator": operator,
        "builtInControls": ["mfa"],
        "customAuthenticationFactors": [],
        "termsOfUse": [],
    }


def policies(mfa_state: str) -> list[dict[str, Any]]:
    everyone = {"includeUsers": ["All"], "excludeGroups": [BREAK_GLASS_GROUP]}
    return [
        policy("Require MFA for all users", state=mfa_state, users=everyone, grant=mfa()),
        policy(
            "Block legacy authentication",
            users=everyone,
            clientAppTypes=["exchangeActiveSync", "other"],
            grant={
                "operator": "OR",
                "builtInControls": ["block"],
                "customAuthenticationFactors": [],
                "termsOfUse": [],
            },
        ),
        policy(
            "Phishing-resistant MFA for administrators",
            users={
                "includeRoles": [GLOBAL_ADMIN, PRIVILEGED_ROLE_ADMIN, SECURITY_ADMIN],
                "excludeUsers": BREAK_GLASS_USERS,
            },
            grant={
                "operator": "OR",
                "builtInControls": [],
                "customAuthenticationFactors": [],
                "termsOfUse": [],
                "authenticationStrength": {
                    "id": "00000000-0000-0000-0000-000000000004",
                    "displayName": "Phishing-resistant MFA",
                },
            },
            session={
                "signInFrequency": {
                    "value": 8,
                    "type": "hours",
                    "authenticationType": "primaryAndSecondaryAuthentication",
                    "frequencyInterval": "timeBased",
                    "isEnabled": True,
                },
                "persistentBrowser": None,
                "applicationEnforcedRestrictions": None,
                "cloudAppSecurity": None,
                "disableResilienceDefaults": None,
            },
        ),
        policy(
            "Block sign-ins from outside Canada",
            state="enabledForReportingButNotEnforced",
            users=everyone,
            locations={"includeLocations": ["All"], "excludeLocations": [CANADA]},
            grant={
                "operator": "OR",
                "builtInControls": ["block"],
                "customAuthenticationFactors": [],
                "termsOfUse": [],
            },
        ),
        policy(
            "Compliant or hybrid-joined device for Finance",
            users={"includeGroups": [FINANCE]},
            applications={
                "includeApplications": ["Office365"],
                "excludeApplications": [],
                "includeUserActions": [],
            },
            platforms={"includePlatforms": ["windows", "macOS"], "excludePlatforms": []},
            grant={
                "operator": "OR",
                "builtInControls": ["compliantDevice", "domainJoinedDevice"],
                "customAuthenticationFactors": [],
                "termsOfUse": [],
            },
        ),
        policy(
            "MFA for risky sign-ins",
            users=everyone,
            signInRiskLevels=["high", "medium"],
            grant=mfa(),
            session={
                "signInFrequency": {
                    "value": None,
                    "type": None,
                    "authenticationType": "primaryAndSecondaryAuthentication",
                    "frequencyInterval": "everyTime",
                    "isEnabled": True,
                },
                "persistentBrowser": None,
                "applicationEnforcedRestrictions": None,
                "cloudAppSecurity": None,
                "disableResilienceDefaults": None,
            },
        ),
    ]


NAMED_LOCATIONS = [
    {
        "@odata.type": "#microsoft.graph.countryNamedLocation",
        "id": CANADA,
        "displayName": "Canada (fictional location)",
        "countriesAndRegions": ["CA"],
        "includeUnknownCountriesAndRegions": False,
    },
    {
        "@odata.type": "#microsoft.graph.ipNamedLocation",
        "id": HEAD_OFFICE,
        "displayName": "Head office (fictional)",
        "isTrusted": True,
        "ipRanges": [
            {"@odata.type": "#microsoft.graph.iPv4CidrRange", "cidrAddress": "192.0.2.0/24"}
        ],
    },
]

DAYS = (
    ("030", "2026-09-30T05:30:00Z", "enabled"),
    ("031", "2026-10-01T05:30:00Z", "disabled"),
    ("034", "2026-10-04T05:30:00Z", "enabled"),
)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for day, taken, state in DAYS:
        raw = {
            "schema": "adjudicator.ca-raw/1",
            "tenantId": TENANT,
            "takenAt": taken,
            "policies": policies(state),
            "namedLocations": NAMED_LOCATIONS,
            "missing": [],
        }
        (OUT / f"ca-day-{day}.json").write_text(
            json.dumps(raw, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
    print(f"Wrote {len(DAYS)} fictional Conditional Access collections to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
