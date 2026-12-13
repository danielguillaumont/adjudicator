"""Generate 90 days of fictional Maester and ScubaGear output for Harbourline.

Deterministic: the same seed always produces byte-identical files.

    python scripts/fixtures/generate.py                       # writes fixtures/harbourline
    python scripts/fixtures/generate.py --out DIR --seed 7

Tenant: "Harbourline Dental Group (fictional)", domain ``harbourline.example``.
Every identifier is invented; IPs come from the documentation ranges.

The story (day 1 = 2026-09-01):

* daily Maester at about 06:00 UTC, weekly ScubaGear at about 07:00 UTC;
* day 25: the owner records a ruling that PR.AA-03 (authentication) is effective;
* day 31: the "Require MFA for all users" Conditional Access policy is
  disabled; Maester fails for 3 days (31-33) and ScubaGear fails on day 33;
  the policy is restored on day 34;
* day 52: legacy authentication is allowed for the break-glass group; the
  owner records an exception with a 30-day expiry (see story.json);
* days 60-64: collector outage, no runs at all (these days are unknown);
* day 75: a new privileged role assignment without an activation alert flips
  ScubaGear MS.AAD.7.9v1 to Warning and Maester MT.1032 to Investigate.

Standard library only, so it runs anywhere Python 3.12 does.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from collections.abc import Callable
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCUBA_TEMPLATE = (
    ROOT / "fixtures" / "contract" / "scubagear" / "v2.0.0" / "ScubaResults_sample.json"
)
DEFAULT_OUT = ROOT / "fixtures" / "harbourline"
DEFAULT_SEED = 20260901

START = date(2026, 9, 1)
DAYS = 90
OUTAGE_DAYS = frozenset(range(60, 65))
SCUBA_DAYS = tuple(d for d in range(5, DAYS + 1, 7) if d not in OUTAGE_DAYS)
MAESTER_DAYS = tuple(d for d in range(1, DAYS + 1) if d not in OUTAGE_DAYS)

TENANT_NAME = "Harbourline Dental Group (fictional)"
DOMAIN = "harbourline.example"
MAESTER_VERSION = "2.1.0"
SCUBA_VERSION = "2.0.0"

MFA_OFF = frozenset({31, 32, 33})
LEGACY_FROM = 52
EXCEPTION_DAYS = 30
PRIV_FROM = 75
EXCHANGE_ERROR_DAY = 20
RULING_DAY = 25

# Maester test metadata (IDs, titles, severities) from the Maester project
# (https://github.com/maester365/maester, MIT licence).
MAESTER_TESTS: tuple[tuple[str, str, str, str], ...] = (
    (
        "MT.1001",
        "At least one Conditional Access policy is configured with device compliance.",
        "Medium",
        "entra",
    ),
    (
        "MT.1003",
        "At least one Conditional Access policy is configured with All Apps.",
        "High",
        "entra",
    ),
    (
        "MT.1004",
        "At least one Conditional Access policy is configured with All Apps and All Users.",
        "High",
        "entra",
    ),
    (
        "MT.1005",
        "All Conditional Access policies are configured to exclude at least one emergency/break glass account or group.",
        "High",
        "entra",
    ),
    (
        "MT.1006",
        "At least one Conditional Access policy is configured to require MFA for admins.",
        "High",
        "entra",
    ),
    (
        "MT.1007",
        "At least one Conditional Access policy is configured to require MFA for all users.",
        "High",
        "entra",
    ),
    (
        "MT.1008",
        "At least one Conditional Access policy is configured to require MFA for Azure management.",
        "High",
        "entra",
    ),
    (
        "MT.1009",
        "At least one Conditional Access policy is configured to block other legacy authentication.",
        "High",
        "entra",
    ),
    (
        "MT.1010",
        "At least one Conditional Access policy is configured to block legacy authentication for Exchange ActiveSync.",
        "High",
        "entra",
    ),
    (
        "MT.1011",
        "At least one Conditional Access policy is configured to secure security info registration only from a trusted location.",
        "Medium",
        "entra",
    ),
    (
        "MT.1012",
        "At least one Conditional Access policy is configured to require MFA for risky sign-ins.",
        "Medium",
        "entra",
    ),
    (
        "MT.1013",
        "At least one Conditional Access policy is configured to require new password when user risk is high.",
        "Medium",
        "entra",
    ),
    (
        "MT.1016",
        "At least one Conditional Access policy is configured to require MFA for guest access.",
        "High",
        "entra",
    ),
    ("MT.1029", "Stale accounts are not assigned to privileged roles.", "High", "entra"),
    ("MT.1032", "Limited number of Global Admins are assigned.", "High", "entra"),
    ("MT.1033", "Users should be blocked from using legacy authentication.", "High", "entra"),
    ("MT.1034", "Emergency access users should not be blocked.", "High", "entra"),
    ("MT.1039", "Ensure MailTips are enabled for end users", "Low", "exchange"),
    ("MT.1041", "Ensure users installing Outlook add-ins is not allowed", "Medium", "exchange"),
    ("MT.1042", "Restrict dial-in users from bypassing a meeting lobby", "Medium", "teams"),
    ("MT.1046", "Restrict anonymous users from joining meetings", "Medium", "teams"),
    (
        "MT.1052",
        "At least one Conditional Access policy is targeting the Device Code authentication flow.",
        "High",
        "entra",
    ),
    ("MT.1057", "App registrations should no longer use secrets.", "Medium", "entra"),
    ("MT.1062", "Ensure Direct Send is set to be rejected", "Medium", "exchange"),
    ("MT.1068", "Restrict non-admin users from creating tenants.", "Medium", "entra"),
)
P2_REQUIRED = frozenset({"MT.1012", "MT.1013", "MT.1029"})
PERSISTENT_MAESTER_FAILS = frozenset({"MT.1041", "MT.1057"})
BLOCKS = {"entra": "Maester/Entra", "exchange": "Maester/Exchange", "teams": "Maester/Teams"}
SERVICES = {"entra": "Graph", "exchange": "ExchangeOnline", "teams": "Teams"}

# ScubaGear baseline for Harbourline: everything automatable passes except these.
SCUBA_STABLE = {
    "MS.AAD.8.2v1": ("Warning", "Requirement not met: all members can invite guests."),
    "MS.SHAREPOINT.3.1v1": ("Fail", 'Requirement not met: "Anyone" links expire after 90 days.'),
    "MS.POWERBI.6.1v1": ("Warning", "Requirement not met"),
}
SCUBA_OMITTED = (
    "MS.TEAMS.5.1v2",
    "Warning",
    "Teams apps are managed by the MSP (fictional).",
    "2027-03-31",
)
SCUBA_INCORRECT = (
    "MS.EXO.3.1v1",
    "Fail",
    "DKIM is signed by the mail gateway, which ScubaGear cannot see (fictional).",
)


@dataclass(frozen=True)
class Identity:
    tenant_id: str
    breakglass: tuple[tuple[str, str], ...]
    breakglass_group: str
    mfa_policy: str
    legacy_policy: str
    contractor: tuple[str, str]
    operator: str


def _uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def make_identity(rng: random.Random, domain: str = DOMAIN) -> Identity:
    return Identity(
        tenant_id=_uuid(rng),
        breakglass=(
            (f"breakglass-01@{domain}", _uuid(rng)),
            (f"breakglass-02@{domain}", _uuid(rng)),
        ),
        breakglass_group=_uuid(rng),
        mfa_policy=_uuid(rng),
        legacy_policy=_uuid(rng),
        contractor=(f"it-contractor@{domain}", _uuid(rng)),
        operator=f"collector@{domain}",
    )


def day_date(day: int) -> date:
    return START + timedelta(days=day - 1)


def run_time(rng: random.Random, day: int, hour: int) -> datetime:
    base = datetime.combine(day_date(day), datetime.min.time(), tzinfo=UTC)
    return base + timedelta(hours=hour, minutes=rng.randrange(0, 20), seconds=rng.randrange(0, 60))


def iso_z(moment: datetime, millis: int = 0) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{millis:03d}Z"


# ---------------------------------------------------------------- Maester


def maester_outcome(test_id: str, day: int) -> tuple[str, str | None]:
    """Result and, for skips, the reason. Pure function of the story."""
    if test_id in P2_REQUIRED:
        return "Skipped", "This test requires a Microsoft Entra ID P2 licence."
    if test_id == "MT.1007" and day in MFA_OFF:
        return "Failed", None
    if test_id in {"MT.1009", "MT.1033"} and day >= LEGACY_FROM:
        return "Failed", None
    if test_id == "MT.1032" and day >= PRIV_FROM:
        return "Investigate", None
    if test_id == "MT.1039" and day == EXCHANGE_ERROR_DAY:
        return "Error", None
    if test_id in PERSISTENT_MAESTER_FAILS:
        return "Failed", None
    return "Passed", None


def maester_detail(test_id: str, result: str, ident: Identity) -> str:
    (bg1, bg1_id), (bg2, bg2_id) = ident.breakglass
    if test_id == "MT.1005" and result == "Passed":
        return (
            "Well done. All Conditional Access policies exclude the emergency access group "
            f"({ident.breakglass_group}) with members {bg1} and {bg2}."
        )
    if test_id == "MT.1007" and result == "Failed":
        return (
            f'The policy "Require MFA for all users" ({ident.mfa_policy}) is disabled. '
            "No enabled policy requires MFA for all users."
        )
    if test_id == "MT.1009" and result == "Failed":
        return (
            f'The policy "Block legacy authentication" ({ident.legacy_policy}) excludes the '
            f"emergency access group ({ident.breakglass_group})."
        )
    if test_id == "MT.1033" and result == "Failed":
        return (
            "These users are not blocked from legacy authentication:\n\n"
            f"| User | Object ID |\n| --- | --- |\n| {bg1} | {bg1_id} |\n| {bg2} | {bg2_id} |"
        )
    if test_id == "MT.1011" and result == "Passed":
        return (
            'Well done. Security info registration is limited to the named location "Head office" '
            "(203.0.113.0/24, 2001:db8:4a::/48)."
        )
    if test_id == "MT.1032" and result == "Investigate":
        user, object_id = ident.contractor
        return (
            "Review the new privileged role assignment: Privileged Role Administrator was assigned "
            f"to {user} ({object_id}) without an activation alert."
        )
    if test_id == "MT.1041" and result == "Failed":
        return "Users can install Outlook add-ins from the store."
    if test_id == "MT.1057" and result == "Failed":
        return 'The app registration "Imaging bridge (fictional)" still uses a client secret.'
    if result == "Passed":
        return "Well done. The tenant meets this test."
    if result == "Error":
        return "The Exchange Online connection was not available, so this test could not run."
    if result == "Skipped":
        return "This test was skipped."
    return "The tenant does not meet this test. See the help link for how to fix it."


def maester_report(
    rng: random.Random,
    ident: Identity,
    day: int,
    *,
    tenant_name: str = TENANT_NAME,
    outcome: Callable[[str, int], tuple[str, str | None]] = maester_outcome,
) -> tuple[datetime, dict[str, Any]]:
    executed = run_time(rng, day, 6)
    tests: list[dict[str, Any]] = []
    for index, (test_id, title, severity, product) in enumerate(MAESTER_TESTS, start=1):
        result, skipped_reason = outcome(test_id, day)
        name = f"{test_id}: {title}"
        tests.append(
            {
                "Index": index,
                "Id": test_id,
                "Title": title,
                "Name": name,
                "HelpUrl": f"https://maester.dev/docs/tests/{test_id}",
                "Severity": severity,
                "Tag": ["Maester", "Security", "All", test_id],
                "Result": result,
                "ScriptBlock": f"\n        Test-Mt{test_id.replace('.', '')} | Should -Be $true\n    ",
                "ScriptBlockFile": f"/maester-tests/{product}/Test.{test_id}.Tests.ps1",
                "ErrorRecord": [],
                "Block": BLOCKS[product],
                "Product": product,
                "Duration": f"00:00:00.{rng.randrange(80, 990):03d}",
                "ResultDetail": {
                    "TestTitle": title,
                    "TestDescription": f"{title} See the Maester documentation for details.",
                    "TestResult": maester_detail(test_id, result, ident),
                    "TestSkipped": "NotSupported" if result == "Skipped" else None,
                    "SkippedReason": skipped_reason,
                    "TestInvestigate": result == "Investigate",
                    "Severity": severity,
                    "Service": SERVICES[product],
                },
                "Source": "Maester",
                "Suite": None,
            }
        )
    counts = {
        name: sum(1 for t in tests if t["Result"] == name)
        for name in ("Failed", "Passed", "Error", "Investigate", "Skipped", "NotRun")
    }
    blocks = []
    for block in sorted(set(BLOCKS.values())):
        rows = [t for t in tests if t["Block"] == block]
        blocks.append(
            {
                "Name": block,
                "Result": "Failed" if any(t["Result"] == "Failed" for t in rows) else "Passed",
                "FailedCount": sum(1 for t in rows if t["Result"] == "Failed"),
                "PassedCount": sum(1 for t in rows if t["Result"] == "Passed"),
                "ErrorCount": sum(1 for t in rows if t["Result"] == "Error"),
                "InvestigateCount": sum(1 for t in rows if t["Result"] == "Investigate"),
                "SkippedCount": sum(1 for t in rows if t["Result"] == "Skipped"),
                "NotRunCount": 0,
                "TotalCount": len(rows),
                "Tag": ["Maester"],
            }
        )
    duration = f"00:00:{rng.randrange(20, 59):02d}"
    report = {
        "Result": "Failed" if counts["Failed"] else "Passed",
        "FailedCount": counts["Failed"],
        "PassedCount": counts["Passed"],
        "ErrorCount": counts["Error"],
        "InvestigateCount": counts["Investigate"],
        "SkippedCount": counts["Skipped"],
        "NotRunCount": counts["NotRun"],
        "TotalCount": len(tests),
        "ExecutedAt": executed.isoformat().replace("+00:00", "Z"),
        "TotalDuration": duration,
        "UserDuration": duration,
        "DiscoveryDuration": "00:00:02",
        "FrameworkDuration": "00:00:01",
        "TenantId": ident.tenant_id,
        "TenantName": tenant_name,
        "Account": ident.operator,
        "CurrentVersion": MAESTER_VERSION,
        "LatestVersion": MAESTER_VERSION,
        "SchemaVersion": "2.1",
        "CatalogVersion": MAESTER_VERSION,
        "Tests": tests,
        "Blocks": blocks,
    }
    return executed, report


# --------------------------------------------------------------- ScubaGear


def load_scuba_template() -> dict[str, Any]:
    return json.loads(SCUBA_TEMPLATE.read_text(encoding="utf-8-sig"))  # type: ignore[no-any-return]


def scuba_baseline(control_id: str, criticality: str) -> tuple[str, str]:
    if criticality.endswith("Not-Implemented") or criticality.endswith("3rd Party"):
        return "N/A", "This policy is not checked automatically. See the baseline for manual steps."
    if control_id in SCUBA_STABLE:
        return SCUBA_STABLE[control_id]
    return "Pass", "Requirement met"


def scuba_control(control: dict[str, Any], day: int, ident: Identity) -> dict[str, Any]:
    control_id = control["Control ID"]
    criticality = control["Criticality"]
    result, details = scuba_baseline(control_id, criticality)
    (bg1, _), (bg2, _) = ident.breakglass
    if control_id == "MS.AAD.3.2v2" and day in MFA_OFF:
        result = "Fail"
        details = (
            "0 conditional access policy(s) found that meet(s) all requirements. "
            f'The policy "Require MFA for all users" ({ident.mfa_policy}) is disabled.'
        )
    elif control_id == "MS.AAD.1.1v1" and day >= LEGACY_FROM:
        result = "Fail"
        details = (
            "0 conditional access policy(s) found that meet(s) all requirements. "
            f'"Block legacy authentication" ({ident.legacy_policy}) excludes the emergency access '
            f"group ({ident.breakglass_group}): {bg1}, {bg2}."
        )
    elif control_id == "MS.AAD.7.9v1" and day >= PRIV_FROM:
        user, object_id = ident.contractor
        result = "Warning"
        details = (
            f"Requirement not met: Privileged Role Administrator is assigned to {user} "
            f"({object_id}) and its activation triggers no alert."
        )
    entry: dict[str, Any] = {
        "Control ID": control_id,
        "Requirement": control["Requirement"],
        "Result": result,
        "Criticality": criticality,
        "Details": details,
        "OmittedEvaluationResult": "N/A",
        "OmittedEvaluationDetails": "N/A",
        "IncorrectResult": "N/A",
        "IncorrectResultDetails": "N/A",
        "OriginalResult": result,
        "OriginalDetails": details,
        "Comments": [],
        "ResolutionDate": None,
    }
    omit_id, omit_result, omit_reason, omit_until = SCUBA_OMITTED
    if control_id == omit_id:
        entry.update(
            {
                "Result": "Omitted",
                "Details": "Test omitted by user. <span class='comment-heading'>User justification</span>"
                f'"{omit_reason}"',
                "OmittedEvaluationResult": omit_result,
                "OmittedEvaluationDetails": "Requirement not met",
                "OriginalResult": omit_result,
                "OriginalDetails": "Requirement not met",
                "Comments": [omit_reason],
                "ResolutionDate": omit_until,
            }
        )
    wrong_id, wrong_result, wrong_reason = SCUBA_INCORRECT
    if control_id == wrong_id:
        violation = f"1 agency domain(s) found in violation: {DOMAIN}."
        entry.update(
            {
                "Result": "Incorrect result",
                "Details": violation,
                "IncorrectResult": wrong_result,
                "IncorrectResultDetails": violation,
                "OriginalResult": wrong_result,
                "OriginalDetails": violation,
                "Comments": [wrong_reason],
            }
        )
    return entry


SUMMARY_KEYS = {
    "Pass": "Passes",
    "Fail": "Failures",
    "Warning": "Warnings",
    "N/A": "Manual",
    "Omitted": "Omits",
    "Incorrect result": "IncorrectResults",
}


def scuba_report(
    rng: random.Random, ident: Identity, day: int, template: dict[str, Any]
) -> tuple[datetime, str, dict[str, Any]]:
    executed = run_time(rng, day, 7)
    report_uuid = _uuid(rng)
    results: dict[str, list[dict[str, Any]]] = {}
    summary: dict[str, dict[str, int]] = {}
    annotated: dict[str, dict[str, Any]] = {}
    for product, groups in template["Results"].items():
        counts = dict.fromkeys(
            ("Manual", "Failures", "Warnings", "Errors", "Passes", "Omits", "IncorrectResults"), 0
        )
        results[product] = []
        for group in groups:
            controls = [scuba_control(c, day, ident) for c in group["Controls"]]
            for c in controls:
                counts[SUMMARY_KEYS.get(c["Result"], "Errors")] += 1
                if c["OriginalResult"] == "Fail":
                    annotated[c["Control ID"]] = {
                        "Comment": None,
                        "RemediationDate": None,
                        "IncorrectResult": c["Result"] == "Incorrect result",
                    }
            results[product].append(
                {**{k: v for k, v in group.items() if k != "Controls"}, "Controls": controls}
            )
        summary[product] = counts
    meta = dict(template["MetaData"])
    meta.update(
        TenantId=ident.tenant_id,
        DisplayName=TENANT_NAME,
        DomainName=DOMAIN,
        ToolVersion=SCUBA_VERSION,
        TimestampZulu=iso_z(executed, rng.randrange(0, 1000)),
        ReportUUID=report_uuid,
    )
    report = {
        "MetaData": meta,
        "Summary": summary,
        "AnnotatedFailedPolicies": annotated,
        "Results": results,
        "Raw": {
            "baseline_version": "1",
            "module_version": SCUBA_VERSION,
            "date": executed.strftime("%m/%d/%Y %H:%M:%S") + " Coordinated Universal Time",
            "timestamp_zulu": meta["TimestampZulu"],
            "report_uuid": report_uuid,
        },
    }
    return executed, report_uuid, report


# ------------------------------------------------------------------ output


def _write(path: Path, data: Any, *, bom: bool) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    raw = (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def story(seed: int, ident: Identity) -> dict[str, Any]:
    return {
        "schema": "adjudicator.fixture-story.v1",
        "seed": seed,
        "tenant": {
            "display_name": TENANT_NAME,
            "primary_domain": DOMAIN,
            "tenant_guid": ident.tenant_id,
            "operator": ident.operator,
            "break_glass": [upn for upn, _ in ident.breakglass],
        },
        "period": {"start": START.isoformat(), "days": DAYS, "end": day_date(DAYS).isoformat()},
        "schedule": {
            "maester_days": list(MAESTER_DAYS),
            "scubagear_days": list(SCUBA_DAYS),
            "outage_days": sorted(OUTAGE_DAYS),
        },
        "events": [
            {
                "day": 31,
                "date": day_date(31).isoformat(),
                "kind": "drift",
                "description": 'The "Require MFA for all users" policy is disabled for three days.',
                "checks": {
                    "maester:MT.1007": "fail on days 31-33",
                    "scuba:MS.AAD.3.2v2": "fail on day 33",
                },
            },
            {
                "day": LEGACY_FROM,
                "date": day_date(LEGACY_FROM).isoformat(),
                "kind": "drift",
                "description": "Legacy authentication is allowed for the break-glass group.",
                "checks": {
                    "maester:MT.1009": "fail from day 52",
                    "maester:MT.1033": "fail from day 52",
                    "scuba:MS.AAD.1.1v1": "fail from day 54",
                },
            },
            {
                "day": 60,
                "date": day_date(60).isoformat(),
                "kind": "outage",
                "description": "Collector outage: no runs on days 60-64. These days are unknown.",
                "checks": {},
            },
            {
                "day": PRIV_FROM,
                "date": day_date(PRIV_FROM).isoformat(),
                "kind": "drift",
                "description": "A new privileged role assignment has no activation alert.",
                "checks": {
                    "scuba:MS.AAD.7.9v1": "warn from day 75",
                    "maester:MT.1032": "manual from day 75",
                },
            },
        ],
        "rulings": [
            {
                "framework": "nist-csf-2",
                "control": "PR.AA-03",
                "day": RULING_DAY,
                "at": f"{day_date(RULING_DAY).isoformat()}T10:00:00",
                "decision": "effective",
                "freshness_days": 90,
                "note": (
                    "Reviewed the Conditional Access policies: MFA is required for all users "
                    "and admins, and legacy authentication is blocked."
                ),
            }
        ],
        "exceptions": [
            {
                "framework": "cisa-scuba",
                "control": "MS.AAD.1.1v1",
                "day": LEGACY_FROM,
                "starts": day_date(LEGACY_FROM).isoformat(),
                "expires": day_date(LEGACY_FROM + EXCEPTION_DAYS).isoformat(),
                "owner_name": "IT lead (fictional)",
                "justification": (
                    "The break-glass group needs legacy authentication while the old practice "
                    "scanner is replaced. Review before expiry."
                ),
            }
        ],
    }


def generate(out: Path, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Write all fixtures into ``out`` (replacing it) and return the story."""
    rng = random.Random(seed)  # noqa: S311 - fixture data, not security
    ident = make_identity(rng)
    template = load_scuba_template()
    if out.exists():
        shutil.rmtree(out)
    files: list[dict[str, Any]] = []
    for day in range(1, DAYS + 1):
        if day in MAESTER_DAYS:
            executed, report = maester_report(rng, ident, day)
            rel = f"maester/TestResults-{executed:%Y-%m-%d-%H%M%S}.json"
            files.append(
                {
                    "path": rel,
                    "tool": "maester",
                    "day": day,
                    "executed_at": report["ExecutedAt"],
                    "sha256": _write(out / rel, report, bom=False),
                }
            )
        if day in SCUBA_DAYS:
            executed, report_uuid, report = scuba_report(rng, ident, day, template)
            rel = f"scubagear/{executed:%Y-%m-%d}/ScubaResults_{report_uuid}.json"
            files.append(
                {
                    "path": rel,
                    "tool": "scubagear",
                    "day": day,
                    "executed_at": report["MetaData"]["TimestampZulu"],
                    "sha256": _write(out / rel, report, bom=True),
                }
            )
    result = story(seed, ident)
    result["files"] = files
    _write(out / "story.json", result, bom=False)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)
    result = generate(args.out, args.seed)
    print(f"Wrote {len(result['files'])} runs and story.json to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
