"""Write fictional authentication-methods and Secure Score collections for Harbourline (v5 M2).

Shapes follow Microsoft's documented resources (authenticationMethodsPolicy with its
method configurations expanded; secureScore, one object per day). Scores are fictional.
Control names are Microsoft's public control identifiers; their points here are invented.

Story (fixtures/harbourline/story.json): MFA is off from 1 to 3 October, so the admin-MFA
control loses its points for those days; SMS sign-in is switched off on 30 October.
Two Secure Score collections 60 days apart, each Microsoft's 90 days, so the stored history
(about 150 days) reaches past what Microsoft keeps.

    python scripts/fixtures/write_posture_fixtures.py
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "fixtures" / "harbourline-posture"
TENANT = "d5ffead2-0555-4abc-b5f0-734ccd124d13"
BREAK_GLASS_GROUP = "65e471e0-d6c9-4003-ac43-16dfc8663eb4"
IT_ADMINS = "4c67da06-2549-5b74-9ba7-56f8942a7194"
MAX = 612
ODATA = "#microsoft.graph."


def methods(sms: str, fido_all: bool) -> dict[str, Any]:
    def target(group: str) -> dict[str, Any]:
        return {"targetType": "group", "id": group, "isRegistrationRequired": False}

    everyone = {"targetType": "group", "id": "all_users", "isRegistrationRequired": False}
    return {
        "id": "authenticationMethodsPolicy",
        "displayName": "Authentication Methods Policy",
        "lastModifiedDateTime": "2026-10-30T09:12:00Z",
        "policyVersion": "1.5",
        "policyMigrationState": "migrationComplete",
        "authenticationMethodConfigurations": [
            {
                "@odata.type": ODATA + "microsoftAuthenticatorAuthenticationMethodConfiguration",
                "id": "MicrosoftAuthenticator",
                "state": "enabled",
                "excludeTargets": [],
                "includeTargets": [everyone],
            },
            {
                "@odata.type": "#microsoft.graph.fido2AuthenticationMethodConfiguration",
                "id": "Fido2",
                "state": "enabled",
                "excludeTargets": [],
                "includeTargets": [everyone] if fido_all else [target(IT_ADMINS)],
            },
            {
                "@odata.type": "#microsoft.graph.smsAuthenticationMethodConfiguration",
                "id": "Sms",
                "state": sms,
                "excludeTargets": [{"targetType": "group", "id": BREAK_GLASS_GROUP}],
                "includeTargets": [everyone],
            },
            {
                "@odata.type": "#microsoft.graph.voiceAuthenticationMethodConfiguration",
                "id": "Voice",
                "state": "disabled",
                "excludeTargets": [],
                "includeTargets": [everyone],
            },
            {
                "@odata.type": ODATA + "temporaryAccessPassAuthenticationMethodConfiguration",
                "id": "TemporaryAccessPass",
                "state": "enabled",
                "excludeTargets": [],
                "includeTargets": [target(IT_ADMINS)],
            },
        ],
    }


def score(day: date) -> dict[str, Any]:
    controls = {
        "AdminMFAV2": 0 if date(2026, 10, 1) <= day <= date(2026, 10, 3) else 10,
        "BlockLegacyAuthentication": 8,
        "MFARegistrationV2": 9 if day >= date(2026, 8, 20) else 4.5,
        "SelfServicePasswordReset": 1 if day >= date(2026, 9, 10) else 0,
        "OneAdmin": 1,
        "IntegratedApps": 0 if day < date(2026, 11, 12) else 4,
        "SigninRiskPolicy": 7,
        "UserRiskPolicy": 7,
    }
    rest = 352.25 + (6 if day >= date(2026, 10, 30) else 0)  # SMS off: phishing-resistant gain
    current = rest + sum(controls.values())
    return {
        "id": f"{TENANT}_{day.isoformat()}",
        "azureTenantId": TENANT,
        "activeUserCount": 58,
        "licensedUserCount": 64,
        "createdDateTime": f"{day.isoformat()}T00:00:00Z",
        "currentScore": current,
        "maxScore": MAX,
        "enabledServices": ["HasExchange", "HasSharePoint", "HasOD4B"],
        "averageComparativeScores": [],
        "controlScores": [
            {"controlCategory": "Identity", "controlName": name, "score": points, "description": ""}
            for name, points in controls.items()
        ],
        "vendorInformation": {"provider": "SecureScore", "vendor": "Microsoft"},
    }


def write(name: str, data: dict[str, Any]) -> None:
    (OUT / name).write_text(
        json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, taken, sms, fido in (
        ("auth-methods-day-030.json", "2026-09-30T05:40:00Z", "enabled", False),
        ("auth-methods-day-061.json", "2026-10-31T05:40:00Z", "disabled", True),
    ):
        write(
            name,
            {
                "schema": "adjudicator.auth-methods-raw/1",
                "tenantId": TENANT,
                "takenAt": taken,
                "policy": methods(sms, fido),
            },
        )
    for name, last in (
        ("securescore-day-030.json", date(2026, 9, 30)),
        ("securescore-day-090.json", date(2026, 11, 29)),
    ):
        days = [last - timedelta(days=n) for n in range(90)]  # newest first, as Graph sorts
        write(
            name,
            {
                "schema": "adjudicator.securescore-raw/1",
                "tenantId": TENANT,
                "takenAt": f"{last.isoformat()}T05:45:00Z",
                "scores": [score(d) for d in days],
            },
        )
    print(f"Wrote fictional authentication-methods and Secure Score collections to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
