"""Validate documents against the vendored OSCAL 1.2.3 JSON schemas.

The schemas' token pattern uses Unicode property classes that Python's ``re`` can't
compile; they are translated here, in memory, to equivalent Python classes:
``\\p{L}`` to ``[^\\W\\d_]`` (letters) and ``\\p{N}`` to ``\\d`` (Python's Unicode digits,
which covers decimal digits; the schema's other number categories never appear in
Adjudicator's tokens).
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator, FormatChecker

SCHEMAS = Path(__file__).resolve().parents[3] / "fixtures/oscal/schema/1.2.3"
_P = "\\p{"


def _translate(node: Any) -> Any:
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key == "pattern" and isinstance(value, str) and _P in value:
                value = value.replace(_P + "L}", "[^\\W\\d_]").replace(_P + "N}", "\\d")
            out[key] = _translate(value)
        return out
    if isinstance(node, list):
        return [_translate(v) for v in node]
    return node


@cache
def validator(model: str) -> Draft7Validator:
    schema = json.loads((SCHEMAS / f"oscal_{model}_schema.json").read_text(encoding="utf-8"))
    return Draft7Validator(_translate(schema), format_checker=FormatChecker())


def errors(model: str, document: Any) -> list[str]:
    """Every schema error, as 'path: message', sorted. Empty means valid."""
    found = validator(model).iter_errors(document)
    return sorted(f"{'/'.join(map(str, e.absolute_path))}: {e.message[:300]}" for e in found)
