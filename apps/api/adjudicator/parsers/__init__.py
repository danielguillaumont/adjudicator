"""Versioned parsers for tool output. Pure modules."""

from __future__ import annotations

from collections.abc import Callable

from adjudicator.parsers import checks, maester, prowler, scubagear, tcm
from adjudicator.parsers.common import ParsedRun, ParseError, ToolName, decode_json

PARSERS: dict[ToolName, Callable[[bytes], ParsedRun]] = {
    "scubagear": scubagear.parse,
    "maester": maester.parse,
    "prowler": prowler.parse,
    "tcm": tcm.parse,
    "checks": checks.parse,
}
LABELS: dict[ToolName, str] = {
    "scubagear": "ScubaGear",
    "maester": "Maester",
    "prowler": "Prowler",
    "tcm": "Microsoft TCM",
    "checks": "Custom checks",
}


def detect_tool(data: bytes) -> ToolName | None:
    """Best guess at which tool wrote ``data``; None when none match."""
    try:
        document = decode_json(data, tool_label="tool")
    except ParseError:
        return None
    if scubagear.looks_like_scubagear(document):
        return "scubagear"
    if maester.looks_like_maester(document):
        return "maester"
    if prowler.looks_like_prowler(document):
        return "prowler"
    if tcm.looks_like_tcm(document):
        return "tcm"
    if checks.looks_like_checks(document):
        return "checks"
    return None


def parse_runs_for_tool(tool: ToolName, data: bytes) -> tuple[ParsedRun, ...]:
    """Every run in ``data``: several for a multi-tenant Maester report, else one."""
    if tool == "maester":
        try:
            return maester.parse_merged(data)
        except ParseError:
            pass
    return (parse_for_tool(tool, data),)


def parse_for_tool(tool: ToolName, data: bytes) -> ParsedRun:
    """Parse ``data`` as ``tool`` output, naming the right tool when it is the other one."""
    try:
        return PARSERS[tool](data)
    except ParseError:
        other = detect_tool(data)
        if other is not None and other != tool:
            raise ParseError(
                f"This is {LABELS[other]} output, not {LABELS[tool]}. "
                f"Choose {LABELS[other]} and upload it again."
            ) from None
        raise


__all__ = [
    "LABELS",
    "PARSERS",
    "ParseError",
    "ParsedRun",
    "ToolName",
    "detect_tool",
    "parse_for_tool",
    "parse_runs_for_tool",
]
