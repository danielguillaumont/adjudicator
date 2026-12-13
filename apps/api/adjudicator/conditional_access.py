"""Conditional Access policies: normalise, render in plain English, and diff (v5 M1).

Pure. Policies come from ``GET /identity/conditionalAccess/policies`` (Microsoft Graph
v1.0, ``Policy.Read.All``). Field names and allowed values follow Microsoft's
documentation (checked 2026-12-13; sources in ADR 0035). IDs of users, groups,
roles, apps and named locations are resolved to names through a lookup the caller
builds from the identity snapshot; people stay redacted tokens. A value Microsoft
adds later is shown as itself, never dropped.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final

STATE_WORDS: Final = {
    "enabled": "On",
    "disabled": "Off",
    "enabledForReportingButNotEnforced": "Report-only",
}
GRANT_WORDS: Final = {
    "block": "block access",
    "mfa": "multifactor authentication",
    "compliantDevice": "a compliant device",
    "domainJoinedDevice": "a hybrid-joined device",
    "approvedApplication": "an approved client app",
    "compliantApplication": "an app protection policy",
    "passwordChange": "a password change",
    "riskRemediation": "risk remediation",
}
CLIENT_APP_WORDS: Final = {
    "all": "all client apps",
    "browser": "browsers",
    "mobileAppsAndDesktopClients": "mobile and desktop apps",
    "exchangeActiveSync": "Exchange ActiveSync",
    "easSupported": "Exchange ActiveSync",
    "other": "other (legacy) clients",
}
PLATFORM_WORDS: Final = {
    "android": "Android",
    "iOS": "iOS",
    "windows": "Windows",
    "windowsPhone": "Windows Phone",
    "macOS": "macOS",
    "linux": "Linux",
    "all": "any platform",
}
USER_SPECIAL: Final = {
    "All": "all users",
    "None": "no users",
    "GuestsOrExternalUsers": "guests and external users",
}
APP_SPECIAL: Final = {
    "All": "all cloud apps",
    "None": "no cloud apps",
    "Office365": "Office 365",
    "MicrosoftAdminPortals": "Microsoft admin portals",
}
ACTION_WORDS: Final = {
    "urn:user:registersecurityinfo": "registering security info",
    "urn:user:registerdevice": "registering or joining devices",
}
LOCATION_SPECIAL: Final = {"All": "any location", "AllTrusted": "all trusted locations"}

Resolve = Callable[[str, str], str]  # (kind, id) -> label


def _list(value: object) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _labels(
    values: Sequence[str], kind: str, special: Mapping[str, str], resolve: Resolve
) -> list[str]:
    return sorted(special.get(v) or resolve(kind, v) for v in values)


def normalise(policy: Mapping[str, Any], resolve: Resolve) -> dict[str, Any]:
    """The policy in a stable, redacted, readable form: what's stored, rendered and diffed."""
    conditions = _dict(policy.get("conditions"))
    users = _dict(conditions.get("users"))
    apps = _dict(conditions.get("applications"))
    platforms = _dict(conditions.get("platforms"))
    locations = _dict(conditions.get("locations"))
    grant = _dict(policy.get("grantControls"))
    session = _dict(policy.get("sessionControls"))

    include_users = _labels(_list(users.get("includeUsers")), "user", USER_SPECIAL, resolve)
    include_users += _labels(_list(users.get("includeGroups")), "group", {}, resolve)
    include_users += _labels(_list(users.get("includeRoles")), "role", {}, resolve)
    if users.get("includeGuestsOrExternalUsers"):
        include_users.append("guests and external users (by type)")
    exclude_users = _labels(_list(users.get("excludeUsers")), "user", USER_SPECIAL, resolve)
    exclude_users += _labels(_list(users.get("excludeGroups")), "group", {}, resolve)
    exclude_users += _labels(_list(users.get("excludeRoles")), "role", {}, resolve)
    if users.get("excludeGuestsOrExternalUsers"):
        exclude_users.append("guests and external users (by type)")

    strength = _dict(grant.get("authenticationStrength"))
    frequency = _dict(session.get("signInFrequency"))
    browser = _dict(session.get("persistentBrowser"))
    return {
        "id": str(policy.get("id") or ""),
        "name": str(policy.get("displayName") or "(unnamed policy)"),
        "state": str(policy.get("state") or "unknown"),
        "modified": policy.get("modifiedDateTime"),
        "users": {"include": include_users, "exclude": exclude_users},
        "apps": {
            "include": _labels(_list(apps.get("includeApplications")), "app", APP_SPECIAL, resolve),
            "exclude": _labels(_list(apps.get("excludeApplications")), "app", APP_SPECIAL, resolve),
            "actions": sorted(
                ACTION_WORDS.get(a, a) for a in _list(apps.get("includeUserActions"))
            ),
            "filter": bool(apps.get("applicationFilter")),
        },
        "clientApps": sorted(
            CLIENT_APP_WORDS.get(c, c) for c in _list(conditions.get("clientAppTypes"))
        ),
        "platforms": {
            "include": sorted(
                PLATFORM_WORDS.get(p, p) for p in _list(platforms.get("includePlatforms"))
            ),
            "exclude": sorted(
                PLATFORM_WORDS.get(p, p) for p in _list(platforms.get("excludePlatforms"))
            ),
        },
        "locations": {
            "include": _labels(
                _list(locations.get("includeLocations")), "location", LOCATION_SPECIAL, resolve
            ),
            "exclude": _labels(
                _list(locations.get("excludeLocations")), "location", LOCATION_SPECIAL, resolve
            ),
        },
        "signInRisk": sorted(_list(conditions.get("signInRiskLevels"))),
        "userRisk": sorted(_list(conditions.get("userRiskLevels"))),
        "grant": {
            "operator": str(grant.get("operator") or "OR").upper(),
            "controls": sorted(_list(grant.get("builtInControls"))),
            "strength": str(strength.get("displayName") or "") or None,
            "termsOfUse": len(_list(grant.get("termsOfUse"))),
        },
        "session": {
            "signInFrequency": _frequency(frequency),
            "persistentBrowser": str(browser.get("mode")) if browser.get("isEnabled") else None,
            "appEnforced": bool(
                _dict(session.get("applicationEnforcedRestrictions")).get("isEnabled")
            ),
            "cloudAppSecurity": (
                str(_dict(session.get("cloudAppSecurity")).get("cloudAppSecurityType") or "on")
                if _dict(session.get("cloudAppSecurity")).get("isEnabled")
                else None
            ),
        },
    }


def _frequency(control: Mapping[str, Any]) -> str | None:
    if not control.get("isEnabled"):
        return None
    if control.get("frequencyInterval") == "everyTime":
        return "every time"
    value, unit = control.get("value"), control.get("type")
    if isinstance(value, int) and unit in ("days", "hours"):
        return f"every {value} {unit[:-1] if value == 1 else unit}"
    return "on"


# ----------------------------------------------------------------- rendering


def _join(items: Sequence[str], word: str = "and") -> str:
    items = list(items)
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} {word} {items[-1]}"


def grant_phrase(policy: Mapping[str, Any]) -> str:
    grant = policy["grant"]
    controls = list(grant["controls"])
    if "block" in controls:
        return "Blocks access"
    words = [GRANT_WORDS.get(c, c) for c in controls]
    if grant["strength"]:
        words.append(f"the {grant['strength']} authentication strength")
    if grant["termsOfUse"]:
        words.append("accepting the terms of use")
    if not words:
        return "Grants access with no extra requirement"
    return f"Requires {_join(words, 'and' if grant['operator'] == 'AND' else 'or')}"


def render(policy: Mapping[str, Any]) -> str:
    """One paragraph a reviewer can read: who, what, when, and what it does."""
    users, apps = policy["users"], policy["apps"]
    who = _join(users["include"]) or "no users"
    if users["exclude"]:
        who += f" except {_join(users['exclude'])}"
    if apps["actions"]:
        what = f"when {_join(apps['actions'], 'or')}"
    else:
        what = f"for {_join(apps['include']) or 'no cloud apps'}"
        if apps["exclude"]:
            what += f" except {_join(apps['exclude'])}"
        if apps["filter"]:
            what += " (plus an app filter)"
    conditions: list[str] = []
    if policy["clientApps"] and policy["clientApps"] != ["all client apps"]:
        conditions.append(f"from {_join(policy['clientApps'], 'or')}")
    platforms = policy["platforms"]
    if platforms["include"] and platforms["include"] != ["any platform"]:
        conditions.append(f"on {_join(platforms['include'], 'or')}")
    if platforms["exclude"]:
        conditions.append(f"not on {_join(platforms['exclude'], 'or')}")
    locations = policy["locations"]
    if locations["include"] and locations["include"] != ["any location"]:
        conditions.append(f"from {_join(locations['include'], 'or')}")
    if locations["exclude"]:
        conditions.append(f"except from {_join(locations['exclude'], 'or')}")
    if policy["signInRisk"]:
        conditions.append(f"when sign-in risk is {_join(policy['signInRisk'], 'or')}")
    if policy["userRisk"]:
        conditions.append(f"when user risk is {_join(policy['userRisk'], 'or')}")
    text = f"{grant_phrase(policy)} for {who}, {what}"
    if conditions:
        text += ", " + ", ".join(conditions)
    session = policy["session"]
    extras = []
    if session["signInFrequency"]:
        extras.append(f"sign-in again {session['signInFrequency']}")
    if session["persistentBrowser"]:
        extras.append(f"persistent browser {session['persistentBrowser']}")
    if session["appEnforced"]:
        extras.append("app-enforced restrictions")
    if session["cloudAppSecurity"]:
        extras.append(f"Defender for Cloud Apps ({session['cloudAppSecurity']})")
    if extras:
        text += f"; session: {_join(extras)}"
    return text + "."


def state_word(state: str) -> str:
    return STATE_WORDS.get(state, state)


# -------------------------------------------------------------------- diffs

_FIELDS: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("users included", ("users", "include")),
    ("users excluded", ("users", "exclude")),
    ("apps included", ("apps", "include")),
    ("apps excluded", ("apps", "exclude")),
    ("user actions", ("apps", "actions")),
    ("client apps", ("clientApps",)),
    ("platforms included", ("platforms", "include")),
    ("platforms excluded", ("platforms", "exclude")),
    ("locations included", ("locations", "include")),
    ("locations excluded", ("locations", "exclude")),
    ("sign-in risk", ("signInRisk",)),
    ("user risk", ("userRisk",)),
)


def _get(policy: Mapping[str, Any], path: Sequence[str]) -> Any:
    value: Any = policy
    for key in path:
        value = value[key]
    return value


def diff_policy(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """Plain-English lines for what changed in one policy (same id)."""
    lines: list[str] = []
    if old["name"] != new["name"]:
        lines.append(f"renamed from “{old['name']}”")
    if old["state"] != new["state"]:
        lines.append(f"{state_word(old['state'])} → {state_word(new['state'])}")
    for label, path in _FIELDS:
        before, after = set(_get(old, path)), set(_get(new, path))
        added, removed = sorted(after - before), sorted(before - after)
        if added:
            lines.append(f"{label}: added {_join(added)}")
        if removed:
            lines.append(f"{label}: removed {_join(removed)}")
    if grant_phrase(old) != grant_phrase(new):
        lines.append(f"grant: “{grant_phrase(old)}” → “{grant_phrase(new)}”")
    for key, label in (
        ("signInFrequency", "sign-in frequency"),
        ("persistentBrowser", "persistent browser"),
        ("appEnforced", "app-enforced restrictions"),
        ("cloudAppSecurity", "Defender for Cloud Apps"),
    ):
        before, after = old["session"][key], new["session"][key]
        if before != after:
            lines.append(f"{label}: {_word(before)} → {_word(after)}")
    return lines


def _word(value: object) -> str:
    if value is None or value is False:
        return "off"
    if value is True:
        return "on"
    return str(value)


def diff(
    old: Sequence[Mapping[str, Any]], new: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Changes between two snapshots: added, removed and changed policies, by id."""
    before = {p["id"]: p for p in old}
    after = {p["id"]: p for p in new}
    changes: list[dict[str, Any]] = []
    for pid in sorted(after.keys() - before.keys(), key=lambda i: after[i]["name"].lower()):
        p = after[pid]
        changes.append(
            {
                "kind": "added",
                "id": pid,
                "name": p["name"],
                "lines": [f"added ({state_word(p['state'])}): {render(p)}"],
            }
        )
    for pid in sorted(before.keys() - after.keys(), key=lambda i: before[i]["name"].lower()):
        p = before[pid]
        changes.append(
            {
                "kind": "removed",
                "id": pid,
                "name": p["name"],
                "lines": [f"removed (was {state_word(p['state'])})"],
            }
        )
    for pid in sorted(before.keys() & after.keys(), key=lambda i: after[i]["name"].lower()):
        lines = diff_policy(before[pid], after[pid])
        if lines:
            changes.append(
                {"kind": "changed", "id": pid, "name": after[pid]["name"], "lines": lines}
            )
    return changes


# ------------------------------------------------------------- check records


def check_record(policy: Mapping[str, Any]) -> dict[str, Any]:
    """Fields custom checks can use on the ``ca_policies`` target (docs/checks.md)."""
    return {
        "label": policy["name"],
        "name": policy["name"],
        "state": policy["state"],
        "enabled": policy["state"] == "enabled",
        "users_include": list(policy["users"]["include"]),
        "users_exclude": list(policy["users"]["exclude"]),
        "apps_include": list(policy["apps"]["include"]),
        "apps_exclude": list(policy["apps"]["exclude"]),
        "client_apps": list(policy["clientApps"]),
        "grant_controls": list(policy["grant"]["controls"]),
        "blocks": "block" in policy["grant"]["controls"],
        "requires_mfa": "mfa" in policy["grant"]["controls"] or bool(policy["grant"]["strength"]),
        "authentication_strength": policy["grant"]["strength"] or "",
        "all_users": "all users" in policy["users"]["include"],
        "all_apps": "all cloud apps" in policy["apps"]["include"],
        "legacy_clients": bool(
            {"other (legacy) clients", "Exchange ActiveSync"} & set(policy["clientApps"])
        ),
        "report_only": policy["state"] == "enabledForReportingButNotEnforced",
        "risk_based": bool(policy["signInRisk"] or policy["userRisk"]),
        "sign_in_risk": list(policy["signInRisk"]),
        "user_risk": list(policy["userRisk"]),
    }
