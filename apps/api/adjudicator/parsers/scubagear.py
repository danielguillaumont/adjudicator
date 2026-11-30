"""ScubaGear ``ScubaResults_<uuid>.json`` parser. Pure.

Outcome mapping (docs/adr/0004-outcome-mapping.md):

=====================  ==================================================
ScubaGear ``Result``   Adjudicator outcome
=====================  ==================================================
Pass                   pass
Fail                   fail
Warning                warn
N/A                    manual (ScubaGear counts these as "Manual")
Error, Error - …       error
Omitted                skipped, original = OmittedEvaluationResult
Incorrect result       manual, original = IncorrectResult
- (deleted policy)     skipped
=====================  ==================================================
"""

from __future__ import annotations

from typing import Any, Final, Literal

from adjudicator.parsers.common import (
    MAX_RESULTS,
    Outcome,
    ParsedResult,
    ParsedRun,
    ParseError,
    clean_domain,
    decode_json,
    parse_timestamp,
    text_field,
)
from adjudicator.parsers.html_text import html_to_text

PARSER_VERSION: Final = "scubagear-1"
CHECK_PREFIX: Final = "scuba:"

_BASE: Final[dict[str, Outcome]] = {
    # Bandit B105 false positive: "pass" is a result label, not a password.
    "pass": "pass",  # nosec B105
    "fail": "fail",
    "warning": "warn",
    "n/a": "manual",
    "-": "skipped",
}


def map_result(value: object) -> Outcome:
    if not isinstance(value, str):
        return "error"
    key = value.strip().lower()
    if key in _BASE:
        return _BASE[key]
    return "error"


def looks_like_scubagear(document: object) -> bool:
    return (
        isinstance(document, dict)
        and isinstance(document.get("MetaData"), dict)
        and isinstance(document.get("Results"), dict)
    )


def _controls(document: dict[str, Any]) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for product, groups in document["Results"].items():
        if not isinstance(groups, list):
            raise ParseError(f"Results.{str(product)[:40]} is not a list of groups.")
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("Controls"), list):
                raise ParseError(f"A group in Results.{str(product)[:40]} has no Controls list.")
            for control in group["Controls"]:
                if not isinstance(control, dict):
                    raise ParseError("A control entry is not an object.")
                found.append((str(product), group, control))
    return found


def _comments(value: object) -> str | None:
    """Owner comments: a list of strings (or one string) in ScubaGear's config."""
    if isinstance(value, str):
        return value[:2000] or None
    if isinstance(value, list):
        return "; ".join(c for c in value if isinstance(c, str))[:2000] or None
    return None


def _result(product: str, group: dict[str, Any], control: dict[str, Any]) -> ParsedResult:
    control_id = control.get("Control ID")
    if not isinstance(control_id, str) or not control_id.strip():
        raise ParseError("A control has no 'Control ID'.")
    control_id = control_id.strip()[:100]
    raw_result = control.get("Result")
    label = raw_result.strip().lower() if isinstance(raw_result, str) else ""
    details = html_to_text(text_field(control.get("Details")))
    original: Outcome | None = None
    override: Literal["omitted", "incorrect"] | None = None
    note = None
    if label == "omitted":
        outcome: Outcome = "skipped"
        original = map_result(control.get("OmittedEvaluationResult"))
        override = "omitted"
        note = _comments(control.get("Comments"))
        details = html_to_text(text_field(control.get("OmittedEvaluationDetails"))) or details
    elif label == "incorrect result":
        outcome = "manual"
        original = map_result(control.get("IncorrectResult"))
        override = "incorrect"
        note = _comments(control.get("Comments"))
    else:
        outcome = map_result(raw_result)
    criticality = control.get("Criticality")
    title = html_to_text(
        text_field(control.get("Requirement")), drop_classes=frozenset({"policy-indicators"})
    )
    help_url = group.get("GroupReferenceURL")
    return ParsedResult(
        check_ref=f"{CHECK_PREFIX}{control_id}",
        title=title or control_id,
        help_url=help_url
        if isinstance(help_url, str) and help_url.startswith("https://")
        else None,
        outcome=outcome,
        severity=criticality[:40] if isinstance(criticality, str) else None,
        details=details,
        original_outcome=original,
        override=override,
        override_note=note,
        attributes={
            "product": product[:40],
            "group": text_field(group.get("GroupName"), limit=200),
            "criticality": criticality if isinstance(criticality, str) else None,
            "toolResult": raw_result if isinstance(raw_result, str) else None,
            "resolutionDate": control.get("ResolutionDate")
            if isinstance(control.get("ResolutionDate"), str)
            else None,
        },
    )


def parse(data: bytes) -> ParsedRun:
    document = decode_json(data, tool_label="ScubaGear")
    if not looks_like_scubagear(document):
        raise ParseError(
            "This file doesn't look like ScubaGear output: it needs MetaData and Results. "
            "Pick the ScubaResults_<id>.json file from the ScubaGear output folder."
        )
    meta = document["MetaData"]
    tool = meta.get("Tool")
    if isinstance(tool, str) and tool.strip().lower() != "scubagear":
        raise ParseError(f"MetaData.Tool is {tool[:40]!r}, not ScubaGear.")
    entries = _controls(document)
    if len(entries) > MAX_RESULTS:
        raise ParseError(f"The file has more than {MAX_RESULTS} controls.")
    results: dict[str, ParsedResult] = {}
    for product, group, control in entries:
        parsed = _result(product, group, control)
        results[parsed.check_ref] = parsed  # a repeated ID keeps its last entry
    if not results:
        raise ParseError("The ScubaGear file contains no control results.")
    version = meta.get("ToolVersion")
    tenant = meta.get("TenantId")
    name = meta.get("DisplayName")
    return ParsedRun(
        tool="scubagear",
        tool_version=version[:50] if isinstance(version, str) and version else "unknown",
        parser_version=PARSER_VERSION,
        executed_at=parse_timestamp(meta.get("TimestampZulu"), field_name="MetaData.TimestampZulu"),
        tenant_guid=tenant.lower() if isinstance(tenant, str) and tenant else None,
        tenant_name=name[:200] if isinstance(name, str) else None,
        tenant_domain=clean_domain(meta.get("DomainName")),
        results=tuple(results.values()),
    )
