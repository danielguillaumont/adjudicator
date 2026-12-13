"""Maester ``TestResults-*.json`` parser. Pure.

Outcome mapping (docs/adr/0004-outcome-mapping.md):

==================  ======================
Maester ``Result``  Adjudicator outcome
==================  ======================
Passed              pass
Failed              fail
Skipped, NotRun     skipped
Error               error
Investigate         manual
Info                not_applicable
==================  ======================

``Tag`` and ``Block`` are kept in the result attributes.

Multi-tenant reports from ``Merge-MtMaesterResult`` (Maester 2.1+) wrap one result per
tenant in a ``Tenants`` array; ``parse_merged`` returns one run per tenant
(docs/adr/0018-multi-tenant-reports.md).
"""

from __future__ import annotations

from typing import Any, Final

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

PARSER_VERSION: Final = "maester-1"
MAX_TENANTS: Final = 500
CHECK_PREFIX: Final = "maester:"

_MAP: Final[dict[str, Outcome]] = {
    "passed": "pass",
    "failed": "fail",
    "skipped": "skipped",
    "notrun": "skipped",
    "error": "error",
    "investigate": "manual",
    "info": "not_applicable",
}


def map_result(value: object) -> Outcome:
    if not isinstance(value, str):
        return "error"
    return _MAP.get(value.strip().lower(), "error")


def looks_like_merged(document: object) -> bool:
    """A ``Merge-MtMaesterResult`` report: ``{"Tenants": [<Maester result>, ...]}``."""
    return (
        isinstance(document, dict)
        and isinstance(document.get("Tenants"), list)
        and bool(document["Tenants"])
        and all(looks_like_maester(t) for t in document["Tenants"])
    )


def looks_like_maester(document: object) -> bool:
    return (
        isinstance(document, dict)
        and isinstance(document.get("Tests"), list)
        and ("ExecutedAt" in document or "TenantId" in document)
    )


def _version(value: object) -> str:
    """``CurrentVersion`` is a string, or a serialised [version] object."""
    if isinstance(value, str) and value.strip():
        return value.strip()[:50]
    if isinstance(value, dict):
        parts = [value.get(k) for k in ("Major", "Minor", "Build")]
        if all(isinstance(p, int) and p >= 0 for p in parts):
            return ".".join(str(p) for p in parts)
    return "unknown"


def _test_id(test: dict[str, Any]) -> tuple[str, str]:
    test_id = test.get("Id")
    title = test.get("Title")
    if isinstance(test_id, str) and test_id.strip():
        return test_id.strip()[:100], text_field(title, limit=1000) or test_id.strip()
    name = test.get("Name")
    if isinstance(name, str) and ":" in name:
        head, tail = name.split(":", 1)
        return head.strip()[:100], tail.strip()[:1000]
    raise ParseError("A Maester test has no Id and no 'Id: Title' name.")


def _result(test: dict[str, Any]) -> ParsedResult:
    test_id, title = _test_id(test)
    raw_detail = test.get("ResultDetail")
    detail: dict[str, Any] = raw_detail if isinstance(raw_detail, dict) else {}
    outcome = map_result(test.get("Result"))
    text = text_field(detail.get("TestResult"))
    if outcome == "skipped":
        text = text_field(detail.get("SkippedReason")) or text
    severity = test.get("Severity") or detail.get("Severity")
    help_url = test.get("HelpUrl")
    tags = test.get("Tag")
    return ParsedResult(
        check_ref=f"{CHECK_PREFIX}{test_id}",
        title=title,
        help_url=help_url
        if isinstance(help_url, str) and help_url.startswith("https://")
        else None,
        outcome=outcome,
        severity=severity[:40] if isinstance(severity, str) and severity else None,
        details=text,
        attributes={
            "tag": [t[:80] for t in tags if isinstance(t, str)][:50]
            if isinstance(tags, list)
            else [],
            "block": text_field(test.get("Block"), limit=200),
            "toolResult": test.get("Result") if isinstance(test.get("Result"), str) else None,
        },
    )


def parse(data: bytes) -> ParsedRun:
    """One Maester run. A merged report with a single tenant is accepted too."""
    document = decode_json(data, tool_label="Maester")
    if looks_like_merged(document):
        tenants = document["Tenants"]
        if len(tenants) != 1:
            raise ParseError(
                f"This is a multi-tenant Maester report with {len(tenants)} tenants. "
                "Import it as a whole to create one run per tenant."
            )
        return _parse_document(tenants[0], fallback_version=document.get("CurrentVersion"))
    return _parse_document(document)


def parse_merged(data: bytes) -> tuple[ParsedRun, ...]:
    """Every tenant's run in a merged report, or the single run of a plain file."""
    document = decode_json(data, tool_label="Maester")
    if not looks_like_merged(document):
        return (_parse_document(document),)
    tenants = document["Tenants"]
    if len(tenants) > MAX_TENANTS:
        raise ParseError(f"The report has more than {MAX_TENANTS} tenants.")
    runs = tuple(
        _parse_document(t, fallback_version=document.get("CurrentVersion")) for t in tenants
    )
    ids = [r.tenant_guid for r in runs]
    if any(i is None for i in ids):
        raise ParseError(
            "A tenant in this multi-tenant Maester report has no TenantId, so its results "
            "can't be matched to a tenant. Import that tenant's own results file instead."
        )
    duplicates = sorted({i for i in ids if ids.count(i) > 1 and i is not None})
    if duplicates:
        raise ParseError(
            f"Tenant {duplicates[0]} appears more than once in this multi-tenant report. "
            "Import each run's own results file instead."
        )
    return runs


def _parse_document(document: object, *, fallback_version: object = None) -> ParsedRun:
    if not looks_like_maester(document):
        raise ParseError(
            "This file doesn't look like Maester output: it needs Tests and ExecutedAt. "
            "Pick the TestResults-*.json file that Invoke-Maester writes."
        )
    assert isinstance(document, dict)
    tests = document["Tests"]
    if len(tests) > MAX_RESULTS:
        raise ParseError(f"The file has more than {MAX_RESULTS} tests.")
    results: dict[str, ParsedResult] = {}
    for test in tests:
        if not isinstance(test, dict):
            raise ParseError("A Maester test entry is not an object.")
        parsed = _result(test)
        results[parsed.check_ref] = parsed
    if not results:
        raise ParseError("The Maester file contains no test results.")
    tenant = document.get("TenantId")
    name = document.get("TenantName")
    return ParsedRun(
        tool="maester",
        tool_version=_version(document.get("CurrentVersion") or fallback_version),
        parser_version=PARSER_VERSION,
        executed_at=parse_timestamp(document.get("ExecutedAt"), field_name="ExecutedAt"),
        tenant_guid=tenant.lower() if isinstance(tenant, str) and tenant else None,
        tenant_name=name[:200] if isinstance(name, str) else None,
        tenant_domain=clean_domain(document.get("Account"))
        if "@" in str(document.get("Account"))
        else None,
        results=tuple(results.values()),
    )
