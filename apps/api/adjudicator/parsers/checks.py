"""Parser for Adjudicator's own custom-check runs (v5 M0, ``adj checks run``).

The file is written by Adjudicator itself from a ledgered identity snapshot, but it is
parsed like any tool's output: the same size and depth limits, every field checked.
"""

from __future__ import annotations

import re
from typing import Any, Final

from adjudicator.parsers.common import (
    Outcome,
    ParsedResult,
    ParsedRun,
    ParseError,
    clean_domain,
    decode_json,
    parse_timestamp,
    text_field,
)

PARSER_VERSION: Final = "checks-1"
SCHEMA: Final = "adjudicator-checks/1"
_ID = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)+$")
_GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_OUTCOMES: Final[frozenset[str]] = frozenset({"pass", "fail", "skipped"})


def looks_like_checks(document: object) -> bool:
    return isinstance(document, dict) and document.get("schema") == SCHEMA


def parse(data: bytes) -> ParsedRun:
    document: Any = decode_json(data, tool_label="custom checks")
    if not looks_like_checks(document):
        raise ParseError(
            f"This file isn't a custom-check run: it needs schema {SCHEMA}. "
            "Run the checks with `adj checks run`."
        )
    executed = parse_timestamp(document.get("executedAt"), field_name="executedAt")
    tenant = document.get("tenant") if isinstance(document.get("tenant"), dict) else {}
    guid = tenant.get("guid")
    if guid is not None and (not isinstance(guid, str) or not _GUID.match(guid)):
        raise ParseError("The custom-check run has an invalid tenant guid.")
    rows = document.get("results")
    if not isinstance(rows, list) or not rows:
        raise ParseError("The custom-check run has no results.")
    results: list[ParsedResult] = []
    seen: set[str] = set()
    for n, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ParseError(f"Result {n} isn't an object.")
        check_id = row.get("id")
        if not isinstance(check_id, str) or not _ID.match(check_id):
            raise ParseError(f"Result {n} has no valid check id.")
        if check_id in seen:
            raise ParseError(f"Check {check_id} appears twice.")
        seen.add(check_id)
        outcome = row.get("outcome")
        if outcome not in _OUTCOMES:
            raise ParseError(f"Check {check_id} has an unknown outcome {outcome!r}.")
        out: Outcome = outcome
        results.append(
            ParsedResult(
                check_ref=f"custom:{check_id}",
                title=text_field(row.get("title"), limit=300) or check_id,
                help_url=None,
                outcome=out,
                severity=None,
                details=text_field(row.get("details")),
                attributes={
                    "rule": text_field(row.get("rule"), limit=1000),
                    "origin": text_field(row.get("origin"), limit=200),
                },
            )
        )
    return ParsedRun(
        tool="checks",
        tool_version="adjudicator",
        parser_version=PARSER_VERSION,
        executed_at=executed,
        tenant_guid=guid.lower() if isinstance(guid, str) else None,
        tenant_name=text_field(tenant.get("name"), limit=200) or None,
        tenant_domain=clean_domain(tenant.get("domain")),
        results=tuple(results),
    )
