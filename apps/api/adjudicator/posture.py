"""Authentication methods policy and Microsoft Secure Score (v5 M2). Pure.

The authentication methods policy comes from ``GET /policies/authenticationMethodsPolicy``
(its method configurations are expanded automatically); Secure Score from
``GET /security/secureScores`` (one object per day; Microsoft keeps 90). Field names
follow Microsoft's documentation, checked 2026-12-13 (ADR 0036).

Secure Score is **Microsoft's** number. Adjudicator shows it as Microsoft reports it
("412.5 of 610 points") and never turns it into a status or a percentage.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from typing import Any, Final

METHOD_NAMES: Final = {
    "fido2": "Passkeys (FIDO2)",
    "microsoftauthenticator": "Microsoft Authenticator",
    "sms": "SMS",
    "voice": "Voice call",
    "email": "Email one-time passcode",
    "softwareoath": "Third-party software OATH tokens",
    "hardwareoath": "Hardware OATH tokens",
    "temporaryaccesspass": "Temporary Access Pass",
    "x509certificate": "Certificate-based authentication",
    "qrcodepin": "QR code",
}
# Methods that can be intercepted or phished; checks and the screen call them out.
WEAK_METHODS: Final = frozenset({"sms", "voice"})
MIGRATION_WORDS: Final = {
    "premigration": "Pre-migration: legacy MFA and SSPR policies still apply",
    "migrationInProgress": "Migration in progress: legacy policies still apply",
    "migrationComplete": "Migration complete: legacy MFA and SSPR policies are ignored",
}

Resolve = Callable[[str, str], str]


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _targets(items: object, resolve: Resolve) -> list[str]:
    out: list[str] = []
    for item in _list(items):
        if not isinstance(item, dict):
            continue
        target = str(item.get("id") or "")
        if target == "all_users":
            out.append("all users")
        elif target:
            out.append(resolve(str(item.get("targetType") or "group"), target))
    return sorted(out)


def normalise_methods(policy: Mapping[str, Any], resolve: Resolve) -> dict[str, Any]:
    methods: list[dict[str, Any]] = []
    for config in _list(policy.get("authenticationMethodConfigurations")):
        if not isinstance(config, dict) or not config.get("id"):
            continue
        key = str(config["id"]).lower()
        methods.append(
            {
                "key": key,
                "name": METHOD_NAMES.get(key, str(config["id"])),
                "state": str(config.get("state") or "unknown"),
                # includeTargets is on most method types; an absent list is shown as unknown.
                "include": _targets(config.get("includeTargets"), resolve)
                if "includeTargets" in config
                else None,
                "exclude": _targets(config.get("excludeTargets"), resolve),
                "weak": key in WEAK_METHODS,
            }
        )
    methods.sort(key=lambda m: str(m["name"]).lower())
    return {
        "migration": str(policy.get("policyMigrationState") or "unknown"),
        "modified": policy.get("lastModifiedDateTime"),
        "methods": methods,
    }


def _join(items: Sequence[str]) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def render_method(method: Mapping[str, Any]) -> str:
    if method["state"] != "enabled":
        return f"{method['name']}: off."
    if method["include"] is None:
        who = "enabled (who for isn't reported)"
    else:
        who = f"on for {_join(method['include']) or 'nobody'}"
    if method["exclude"]:
        who += f" except {_join(method['exclude'])}"
    return f"{method['name']}: {who}."


def diff_methods(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    if old["migration"] != new["migration"]:
        lines.append(f"migration: {old['migration']} → {new['migration']}")
    before = {m["key"]: m for m in old["methods"]}
    after = {m["key"]: m for m in new["methods"]}
    for key in sorted(
        after.keys() | before.keys(), key=lambda k: (after.get(k) or before[k])["name"].lower()
    ):
        a, b = before.get(key), after.get(key)
        name = (b or a or {"name": key})["name"]
        if a is None:
            lines.append(f"{name}: appeared ({render_method(b or {})})")
            continue
        if b is None:
            lines.append(f"{name}: no longer reported")
            continue
        if a["state"] != b["state"]:
            lines.append(f"{name}: {_on(a['state'])} → {_on(b['state'])}")
        for field, verb in (("include", "includes"), ("exclude", "excludes")):
            x, y = set(a[field] or []), set(b[field] or [])
            if y - x:
                lines.append(f"{name}: now {verb} {_join(sorted(y - x))}")
            if x - y:
                lines.append(f"{name}: no longer {verb} {_join(sorted(x - y))}")
    return lines


def _on(state: str) -> str:
    return "on" if state == "enabled" else "off"


def method_record(method: Mapping[str, Any]) -> dict[str, Any]:
    """Fields custom checks can use on the ``auth_methods`` target (docs/checks.md)."""
    record: dict[str, Any] = {
        "label": method["name"],
        "method": method["key"],
        "enabled": method["state"] == "enabled",
        "weak": method["weak"],
        "exclude": list(method["exclude"]),
    }
    if method["include"] is not None:
        record["include"] = list(method["include"])
        record["all_users"] = "all users" in method["include"]
    return record


# ------------------------------------------------------------- Secure Score


def _decimal(value: object) -> str | None:
    """Microsoft's double as exact text (canonical JSON has no floats)."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return format(Decimal(str(value)).normalize(), "f")
    except InvalidOperation:
        return None


def normalise_score(score: Mapping[str, Any]) -> dict[str, Any] | None:
    created = str(score.get("createdDateTime") or "")
    current, maximum = _decimal(score.get("currentScore")), _decimal(score.get("maxScore"))
    if len(created) < 10 or current is None or maximum is None:
        return None
    controls = []
    for control in _list(score.get("controlScores")):
        if isinstance(control, dict) and control.get("controlName"):
            controls.append(
                {
                    "name": str(control["controlName"]),
                    "category": str(control.get("controlCategory") or ""),
                    "score": _decimal(control.get("score")),
                }
            )
    controls.sort(key=lambda c: str(c["name"]))
    return {
        "day": created[:10],
        "current": current,
        "max": maximum,
        "activeUsers": score.get("activeUserCount")
        if isinstance(score.get("activeUserCount"), int)
        else None,
        "controls": controls,
    }


def score_text(current: str, maximum: str) -> str:
    """ "Microsoft Secure Score: 412.5 of 610 points" — Microsoft's number, as reported."""
    return f"Microsoft Secure Score: {current} of {maximum} points"


def score_changes(days: Sequence[Mapping[str, Any]], limit: int = 20) -> list[str]:
    """Days where Microsoft's score moved, with the controls whose points changed."""
    out: list[str] = []
    for before, after in pairwise(days):
        if before["current"] == after["current"]:
            continue
        prior = {c["name"]: c["score"] for c in before["controls"]}
        moved = [
            f"{c['name']} {prior.get(c['name']) or '0'} → {c['score'] or '0'}"
            for c in after["controls"]
            if prior.get(c["name"]) != c["score"]
        ]
        line = f"{after['day']}: {before['current']} → {after['current']} points"
        if moved:
            line += f" ({', '.join(moved[:5])}{', …' if len(moved) > 5 else ''})"
        out.append(line)
    return out[-limit:]
