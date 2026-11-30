"""Grounded, consent-gated model output. Pure: no FastAPI, no database.

Ported from the original extraction flow. The rules:

* The provider is disabled unless explicitly configured.
* Every request needs explicit consent for that request.
* Model output is untrusted. Every value must cite an exact excerpt of the
  supplied source, or the whole result is rejected.
* Output is a suggestion. Nothing is applied without owner approval.
* Errors never echo provider bodies, source text or keys.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

ProviderName = Literal["disabled", "fake", "anthropic", "openai"]


class ProviderFailure(Exception):
    """A failure that is safe to show: no raw provider output, no secrets."""


class ProviderDisabled(ProviderFailure):
    pass


class GroundingError(ValueError):
    """Model output cited text that is not in the source."""


@dataclass(frozen=True)
class ModelRequest:
    instructions: str
    input_text: str
    json_schema: Mapping[str, Any]
    schema_name: str


class Provider(Protocol):
    name: ProviderName
    model: str

    def complete_json(self, request: ModelRequest) -> dict[str, Any]: ...


def require_excerpt(source: str, excerpt: str) -> None:
    """Reject an excerpt unless it occurs verbatim in ``source``."""
    if not excerpt or not excerpt.strip():
        raise GroundingError("An empty excerpt is not evidence.")
    if excerpt not in source:
        raise GroundingError("The model cited an excerpt that is not in the source text.")


@dataclass
class FakeProvider:
    """Deterministic offline provider for tests and demos.

    ``responses`` are returned in order. A response may be a dict (returned as
    the model's JSON), the string ``"refusal"``, ``"timeout"`` or ``"invalid"``,
    or a callable that receives the request.
    """

    responses: Sequence[dict[str, Any] | str | Callable[[ModelRequest], dict[str, Any]]] = ()
    model: str = "fake-model"
    name: ProviderName = "fake"
    requests: list[ModelRequest] = field(default_factory=list)

    def complete_json(self, request: ModelRequest) -> dict[str, Any]:
        self.requests.append(request)
        index = len(self.requests) - 1
        if index >= len(self.responses):
            raise ProviderFailure("The fake provider has no scripted response left.")
        response = self.responses[index]
        if callable(response):
            return response(request)
        if response == "refusal":
            raise ProviderFailure("The model declined the request; nothing was saved.")
        if response == "timeout":
            raise ProviderFailure("The model provider timed out; nothing was saved.")
        if response == "invalid":
            raise ProviderFailure("The model returned invalid JSON; nothing was saved.")
        if isinstance(response, dict):
            copied: dict[str, Any] = json.loads(json.dumps(response))
            return copied
        raise ProviderFailure("Unsupported scripted fake response.")
