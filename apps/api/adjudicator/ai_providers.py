"""Model providers behind ``grounded_extraction.Provider``: Anthropic, OpenAI, offline.

Standard library HTTP only (see docs/adr/0007-frameworks-and-mappings.md).
Errors never include response bodies, request text or keys. The model name
always comes from configuration (``ADJ_AI_MODEL``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from adjudicator.config import Settings
from adjudicator.grounded_extraction import (
    ModelRequest,
    Provider,
    ProviderDisabled,
    ProviderFailure,
    ProviderName,
)

ANTHROPIC_URL: Final = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION: Final = "2026-10-21"
OPENAI_URL: Final = "https://api.openai.com/v1/responses"
MAX_OUTPUT_TOKENS: Final = 16000
MAX_RESPONSE_BYTES: Final = 2 * 1024 * 1024

# (url, headers, body, timeout seconds) -> (HTTP status, response body)
Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


def urllib_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> tuple[int, bytes]:
    if not url.startswith("https://"):
        raise ProviderFailure("Model providers are only called over HTTPS.")
    # Only the fixed HTTPS endpoints above reach here (checked on the line before).
    request = Request(url, data=body, headers=headers, method="POST")  # noqa: S310
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosec B310
            return int(response.status), response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        # Never read or expose the error body: it may echo the request.
        return int(exc.code), b""
    except TimeoutError:
        raise ProviderFailure("The model provider timed out; nothing was saved.") from None
    except (URLError, OSError):
        raise ProviderFailure(
            "The model provider couldn't be reached; nothing was saved."
        ) from None


def _default_transport() -> Transport:
    # A factory, not a class-level default: a function stored on the class
    # would look like a method to static analysis (and to ``Class.transport``).
    return urllib_transport


def _http_problem(status: int) -> ProviderFailure:
    if status in (401, 403):
        return ProviderFailure(
            f"The model provider rejected the API key (HTTP {status}). Check ADJ_AI_API_KEY."
        )
    if status == 404:
        return ProviderFailure(
            "The model provider doesn't know that model (HTTP 404). Check ADJ_AI_MODEL."
        )
    if status == 429:
        return ProviderFailure(
            "The model provider is rate limiting requests (HTTP 429). Try again later."
        )
    return ProviderFailure(
        f"The model provider rejected the request (HTTP {status}); nothing was saved."
    )


def _decode(raw: bytes) -> Any:
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderFailure("The model provider's response was too large; nothing was saved.")
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        raise ProviderFailure(
            "The model provider returned an invalid response; nothing was saved."
        ) from None


def _json_object(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except ValueError:
        raise ProviderFailure("The model returned invalid JSON; nothing was saved.") from None
    if not isinstance(value, dict):
        raise ProviderFailure("The model returned an unexpected result; nothing was saved.")
    return value


def _require(api_key: str, model: str) -> None:
    if not api_key.strip():
        raise ProviderFailure("Set ADJ_AI_API_KEY to use the AI provider.")
    if not model.strip():
        raise ProviderFailure("Set ADJ_AI_MODEL to the model name to use.")


@dataclass
class AnthropicProvider:
    api_key: str = field(repr=False)
    model: str
    timeout: float = 120.0
    transport: Transport = field(default_factory=_default_transport)
    name: ProviderName = "anthropic"

    def __post_init__(self) -> None:
        _require(self.api_key, self.model)

    def complete_json(self, request: ModelRequest) -> dict[str, Any]:
        body = {
            "model": self.model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "system": request.instructions,
            "messages": [{"role": "user", "content": request.input_text}],
            "output_config": {"format": {"type": "json_schema", "schema": request.json_schema}},
        }
        status, raw = self.transport(
            ANTHROPIC_URL,
            {
                "content-type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": ANTHROPIC_VERSION,
            },
            json.dumps(body).encode("utf-8"),
            self.timeout,
        )
        if status != 200:
            raise _http_problem(status)
        document = _decode(raw)
        if not isinstance(document, dict):
            raise ProviderFailure(
                "The model provider returned an invalid response; nothing was saved."
            )
        stop = document.get("stop_reason")
        if stop == "refusal":
            raise ProviderFailure("The model declined the request; nothing was saved.")
        if stop == "max_tokens":
            raise ProviderFailure("The model's answer was cut off; nothing was saved.")
        texts = [
            block.get("text")
            for block in document.get("content") or []
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        if len(texts) != 1 or not isinstance(texts[0], str):
            raise ProviderFailure("The model's answer didn't contain one structured result.")
        return _json_object(texts[0])


@dataclass
class OpenAIProvider:
    api_key: str = field(repr=False)
    model: str
    timeout: float = 120.0
    transport: Transport = field(default_factory=_default_transport)
    name: ProviderName = "openai"

    def __post_init__(self) -> None:
        _require(self.api_key, self.model)

    def complete_json(self, request: ModelRequest) -> dict[str, Any]:
        body = {
            "model": self.model,
            "instructions": request.instructions,
            "input": [{"role": "user", "content": request.input_text}],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": request.schema_name,
                    "strict": True,
                    "schema": request.json_schema,
                }
            },
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "store": False,
        }
        status, raw = self.transport(
            OPENAI_URL,
            {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json.dumps(body).encode("utf-8"),
            self.timeout,
        )
        if status != 200:
            raise _http_problem(status)
        document = _decode(raw)
        if not isinstance(document, dict) or document.get("status") != "completed":
            raise ProviderFailure("The model's answer wasn't completed; nothing was saved.")
        parts: list[Any] = []
        for item in document.get("output") or []:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for chunk in item.get("content") or []:
                if isinstance(chunk, dict) and chunk.get("type") == "refusal":
                    raise ProviderFailure("The model declined the request; nothing was saved.")
                if isinstance(chunk, dict) and chunk.get("type") == "output_text":
                    parts.append(chunk.get("text"))
        if len(parts) != 1 or not isinstance(parts[0], str):
            raise ProviderFailure("The model's answer didn't contain one structured result.")
        return _json_object(parts[0])


_WORD = re.compile(r"[a-z]{4,}")
_STOP: Final = frozenset(
    {
        "that",
        "this",
        "with",
        "from",
        "have",
        "been",
        "into",
        "must",
        "should",
        "shall",
        "users",
        "user",
        "their",
        "they",
        "which",
        "where",
        "when",
        "will",
        "each",
        "other",
        "than",
        "only",
        "used",
        "using",
        "managed",
        "organization",
        "organizational",
        "access",
        "policy",
        "policies",
        "configured",
        "least",
        "conditional",
        "block",
        "blocked",
        "require",
        "required",
        "enabled",
        "agency",
        "agencies",
        "microsoft",
        "tenant",
        "assigned",
    }
)


@dataclass
class OfflineProvider:
    """Deterministic, network-free provider (``ADJ_AI_PROVIDER=fake``) for demos and e2e tests.

    It picks the control whose text shares the most words with the check title
    and quotes that control's whole text, so its answers always validate. It is
    not a real model and says so in every rationale.
    """

    model: str = "offline-keyword-match"
    name: ProviderName = "fake"

    def complete_json(self, request: ModelRequest) -> dict[str, Any]:
        data = json.loads(request.input_text)
        title_words = set(_WORD.findall(data["check"]["title"].lower())) - _STOP
        best: tuple[int, str, str, list[str]] | None = None
        for control in data["controls"]:
            shared = sorted(title_words & set(_WORD.findall(control["text"].lower())))
            if shared and (best is None or len(shared) > best[0]):
                best = (len(shared), control["ref"], control["text"], shared)
        if best is None:
            return {"mappings": []}
        _, ref, text, shared = best
        return {
            "mappings": [
                {
                    "controlRef": ref,
                    "rationale": "Offline keyword match (not a model): shares "
                    + ", ".join(shared[:4])
                    + ".",
                    "excerpt": text,
                }
            ]
        }


def provider_from_settings(settings: Settings) -> Provider:
    name = settings.ai_provider.strip().lower()
    if name in ("", "disabled"):
        raise ProviderDisabled(
            "AI suggestions are off. Set ADJ_AI_PROVIDER (anthropic or openai), ADJ_AI_MODEL "
            "and ADJ_AI_API_KEY to turn them on."
        )
    if name == "anthropic":
        return AnthropicProvider(
            settings.ai_api_key, settings.ai_model, settings.ai_timeout_seconds
        )
    if name == "openai":
        return OpenAIProvider(settings.ai_api_key, settings.ai_model, settings.ai_timeout_seconds)
    if name == "fake":
        return OfflineProvider()
    raise ProviderDisabled(f"Unknown ADJ_AI_PROVIDER {name!r}. Use anthropic, openai or disabled.")


def describe(settings: Settings) -> dict[str, Any]:
    """What the UI shows before asking for consent. Never includes the key."""
    name = settings.ai_provider.strip().lower() or "disabled"
    enabled = name in ("anthropic", "openai", "fake")
    model = (
        settings.ai_model
        if name in ("anthropic", "openai")
        else ("offline-keyword-match" if name == "fake" else "")
    )
    return {"enabled": enabled, "provider": name, "model": model or None}
