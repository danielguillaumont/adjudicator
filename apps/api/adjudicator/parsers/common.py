"""Shared parser types and input limits. Pure: no FastAPI, no database."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Literal

Outcome = Literal["pass", "fail", "warn", "manual", "skipped", "error", "not_applicable"]
ToolName = Literal["scubagear", "maester", "prowler", "tcm", "checks"]

MAX_UPLOAD_BYTES: Final = 50 * 1024 * 1024
MAX_JSON_DEPTH: Final = 64
MAX_RESULTS: Final = 5_000


class ParseError(ValueError):
    """The file is not valid output of the claimed tool. The message is safe to show."""


@dataclass(frozen=True)
class ParsedResult:
    check_ref: str
    title: str
    help_url: str | None
    outcome: Outcome
    severity: str | None
    details: str
    original_outcome: Outcome | None = None
    override: Literal["omitted", "incorrect"] | None = None
    override_note: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ParsedRun:
    tool: ToolName
    tool_version: str
    parser_version: str
    executed_at: datetime
    tenant_guid: str | None
    tenant_name: str | None
    tenant_domain: str | None
    results: tuple[ParsedResult, ...]


def decode_json(data: bytes, *, tool_label: str) -> Any:
    """Decode UTF-8 (with or without BOM) JSON within the size and depth limits."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ParseError(f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if not data.strip():
        raise ParseError("The file is empty.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ParseError(
            f"The file is not UTF-8 text, so it cannot be {tool_label} JSON."
        ) from None
    check_json_depth(text)
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        raise ParseError(
            f"The file is not valid JSON, so it cannot be {tool_label} output."
        ) from None


def check_json_depth(text: str, limit: int = MAX_JSON_DEPTH) -> None:
    """Reject nesting deeper than ``limit`` without recursing (linear scan)."""
    depth = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > limit:
                raise ParseError(f"The JSON is nested more than {limit} levels deep.")
        elif char in "]}":
            depth -= 1


_FRACTION = re.compile(r"(\.\d{6})\d+")


def parse_timestamp(value: object, *, field_name: str) -> datetime:
    """Parse an ISO 8601 timestamp; naive values are treated as UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ParseError(f"{field_name} is missing or not a timestamp.")
    text = _FRACTION.sub(r"\1", value.strip()).replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise ParseError(f"{field_name} is not an ISO 8601 timestamp: {value[:40]!r}.") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


_DOMAIN = re.compile(
    r"^(?=.{3,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def clean_domain(value: object) -> str | None:
    """A lower-case DNS name, or None when ``value`` isn't one."""
    if not isinstance(value, str):
        return None
    candidate = value.strip().lower().rsplit("@", 1)[-1]
    return candidate if _DOMAIN.match(candidate) else None


def text_field(value: object, *, limit: int = 20_000) -> str:
    """Coerce an optional text value; non-strings become empty, long text is cut."""
    if not isinstance(value, str):
        return ""
    return value[:limit]
