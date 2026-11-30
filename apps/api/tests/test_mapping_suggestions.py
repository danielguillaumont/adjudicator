"""AI-suggested mappings, offline: the fake provider, the HTTP providers on a fake
transport, and the API flow from consent to an approved, ledgered mapping."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from adjudicator.ai_providers import (
    ANTHROPIC_URL,
    OPENAI_URL,
    AnthropicProvider,
    OfflineProvider,
    OpenAIProvider,
    describe,
    provider_from_settings,
)
from adjudicator.catalogs import load_bundle
from adjudicator.config import ROOT_DIR, Settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.grounded_extraction import (
    FakeProvider,
    GroundingError,
    ModelRequest,
    ProviderDisabled,
    ProviderFailure,
)
from adjudicator.mapping_suggestions import (
    MAX_SUGGESTIONS,
    CheckSource,
    ConsentRequired,
    ControlSource,
    build_request,
    parse_suggestions,
    suggest,
)
from adjudicator.models import LedgerEntry, Mapping
from adjudicator.routes import frameworks as framework_routes

CONTROLS = [
    ControlSource("PR.AA-03", "Users, services, and hardware are authenticated"),
    ControlSource("DE.CM-03", "Personnel activity and technology usage are monitored"),
]
CHECK = CheckSource("maester:MT.1007", "Conditional Access policies require MFA for all users")
VALID = {
    "mappings": [
        {
            "controlRef": "PR.AA-03",
            "rationale": "Requiring MFA is how users are authenticated.",
            "excerpt": "Users, services, and hardware are authenticated",
        }
    ]
}
KEY = "sk-test-not-a-real-key-123"


def _ask(provider: Any, consent: bool = True) -> list[Any]:
    return suggest(
        provider, check=CHECK, framework_name="NIST CSF", controls=CONTROLS, consent=consent
    )


# ------------------------------------------------------------------ the pure flow


def test_valid_suggestion_is_accepted() -> None:
    provider = FakeProvider(responses=[VALID])
    [suggestion] = _ask(provider)
    assert suggestion.control_ref == "PR.AA-03"
    assert suggestion.excerpt in CONTROLS[0].text
    sent = json.loads(provider.requests[0].input_text)
    assert sent["check"] == {"ref": CHECK.check_ref, "title": CHECK.title}
    assert [c["ref"] for c in sent["controls"]] == ["PR.AA-03", "DE.CM-03"]


def test_an_empty_answer_is_a_valid_no_match() -> None:
    assert _ask(FakeProvider(responses=[{"mappings": []}])) == []


def test_invalid_excerpt_rejects_the_whole_answer() -> None:
    answer = {
        "mappings": [
            VALID["mappings"][0],
            {
                "controlRef": "DE.CM-03",
                "rationale": "Plausible but ungrounded.",
                "excerpt": "Sign-ins are monitored continuously",
            },
        ]
    }
    with pytest.raises(GroundingError, match="isn't in that control"):
        _ask(FakeProvider(responses=[answer]))


def test_excerpt_from_another_control_is_rejected() -> None:
    answer = {"mappings": [{**VALID["mappings"][0], "controlRef": "DE.CM-03"}]}
    with pytest.raises(GroundingError, match=r"DE.CM-03"):
        _ask(FakeProvider(responses=[answer]))


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (
            {"mappings": [{**VALID["mappings"][0], "controlRef": "XX.YY-01"}]},
            "isn't in the framework",
        ),
        ({"mappings": [VALID["mappings"][0]] * 2}, "twice"),
        ({"mappings": [{**VALID["mappings"][0], "rationale": "  "}]}, "no rationale"),
        ({"mappings": [{**VALID["mappings"][0], "excerpt": ""}]}, "isn't in that control"),
        ({"mappings": [{**VALID["mappings"][0], "extra": 1}]}, "expected shape"),
        ({"mappings": "PR.AA-03"}, "expected shape"),
        ({"answer": []}, "expected shape"),
        ({"mappings": [VALID["mappings"][0]] * (MAX_SUGGESTIONS + 1)}, "more than"),
    ],
)
def test_malformed_answers_are_rejected(answer: dict[str, Any], message: str) -> None:
    with pytest.raises(GroundingError, match=message):
        parse_suggestions(answer, CONTROLS)


@pytest.mark.parametrize(
    ("scripted", "message"),
    [("refusal", "declined"), ("timeout", "timed out"), ("invalid", "invalid JSON")],
)
def test_provider_failures_surface_safely(scripted: str, message: str) -> None:
    with pytest.raises(ProviderFailure, match=message):
        _ask(FakeProvider(responses=[scripted]))


def test_nothing_is_sent_without_consent() -> None:
    provider = FakeProvider(responses=[VALID])
    with pytest.raises(ConsentRequired):
        _ask(provider, consent=False)
    assert provider.requests == []


def test_the_offline_provider_always_grounds_its_answer() -> None:
    check = CheckSource("maester:MT.1007", "Every sign-in is authenticated with MFA")
    [suggestion] = suggest(
        OfflineProvider(), check=check, framework_name="NIST CSF", controls=CONTROLS, consent=True
    )
    assert suggestion.control_ref == "PR.AA-03" and "not a model" in suggestion.rationale
    # No shared words: no suggestion, rather than a guess.
    assert _ask(OfflineProvider()) == []


# ------------------------------------------------------------------ HTTP providers


class Transport:
    def __init__(self, status: int, body: Any) -> None:
        self.status, self.body = status, body
        self.calls: list[tuple[str, dict[str, str], dict[str, Any], float]] = []

    def __call__(
        self, url: str, headers: dict[str, str], body: bytes, timeout: float
    ) -> tuple[int, bytes]:
        self.calls.append((url, headers, json.loads(body), timeout))
        raw = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return self.status, raw


def _request() -> ModelRequest:
    return build_request(CHECK, "NIST CSF", CONTROLS)


def test_anthropic_request_shape_and_parsing() -> None:
    transport = Transport(
        200,
        {
            "stop_reason": "end_turn",
            "content": [
                {"type": "thinking", "thinking": ""},
                {"type": "text", "text": json.dumps(VALID)},
            ],
        },
    )
    provider = AnthropicProvider(KEY, "model-from-config", timeout=7, transport=transport)
    assert provider.complete_json(_request()) == VALID
    url, headers, body, timeout = transport.calls[0]
    assert url == ANTHROPIC_URL and timeout == 7
    assert headers["x-api-key"] == KEY and headers["anthropic-version"]
    assert body["model"] == "model-from-config"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["messages"][0]["content"] == _request().input_text
    assert KEY not in repr(provider)


def test_openai_request_shape_and_parsing() -> None:
    transport = Transport(
        200,
        {
            "status": "completed",
            "output": [
                {"type": "reasoning"},
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(VALID)}],
                },
            ],
        },
    )
    provider = OpenAIProvider(KEY, "model-from-config", transport=transport)
    assert provider.complete_json(_request()) == VALID
    url, headers, body, _ = transport.calls[0]
    assert url == OPENAI_URL and headers["Authorization"] == f"Bearer {KEY}"
    assert body["model"] == "model-from-config" and body["store"] is False
    assert body["text"]["format"]["strict"] is True


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (401, b"", "rejected the API key"),
        (404, b"", "doesn't know that model"),
        (429, b"", "rate limiting"),
        (500, b"", "rejected the request"),
        (200, b"not json", "invalid response"),
        (200, {"stop_reason": "refusal", "content": []}, "declined"),
        (200, {"stop_reason": "max_tokens", "content": []}, "cut off"),
        (
            200,
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": "{oops"}]},
            "invalid JSON",
        ),
        (200, {"stop_reason": "end_turn", "content": []}, "one structured result"),
    ],
)
def test_anthropic_failures_never_echo_bodies_or_keys(status: int, body: Any, message: str) -> None:
    provider = AnthropicProvider(KEY, "m", transport=Transport(status, body))
    with pytest.raises(ProviderFailure, match=message) as caught:
        provider.complete_json(_request())
    assert KEY not in str(caught.value) and CHECK.title not in str(caught.value)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"status": "incomplete", "output": []}, "wasn't completed"),
        (
            {
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "refusal"}]}],
            },
            "declined",
        ),
    ],
)
def test_openai_failures(body: Any, message: str) -> None:
    provider = OpenAIProvider(KEY, "m", transport=Transport(200, body))
    with pytest.raises(ProviderFailure, match=message):
        provider.complete_json(_request())


def test_transport_timeouts_become_safe_failures() -> None:
    def timeout(*_args: Any) -> tuple[int, bytes]:
        raise ProviderFailure("The model provider timed out; nothing was saved.")

    with pytest.raises(ProviderFailure, match="timed out"):
        AnthropicProvider(KEY, "m", transport=timeout).complete_json(_request())


def test_provider_comes_from_config_and_is_off_by_default() -> None:
    assert describe(Settings(_env_file=None)) == {  # type: ignore[call-arg]
        "enabled": False,
        "provider": "disabled",
        "model": None,
    }
    with pytest.raises(ProviderDisabled, match="off"):
        provider_from_settings(Settings(_env_file=None))  # type: ignore[call-arg]
    with pytest.raises(ProviderFailure, match="ADJ_AI_MODEL"):
        provider_from_settings(
            Settings(_env_file=None, ai_provider="anthropic", ai_api_key=KEY)  # type: ignore[call-arg]
        )
    configured = Settings(
        _env_file=None, ai_provider="openai", ai_model="configured-model", ai_api_key=KEY
    )  # type: ignore[call-arg]
    provider = provider_from_settings(configured)
    assert provider.model == "configured-model"
    assert describe(configured)["model"] == "configured-model"
    assert KEY not in json.dumps(describe(configured))


# ------------------------------------------------------------------ API flow


@pytest.fixture
def api(client: TestClient, engine: Engine, data_dir: Path) -> TestClient:
    with Session(engine) as session:
        sync_catalogs(session, load_bundle(ROOT_DIR / "catalogs"), data_dir=data_dir)
    return client


def _use(client: TestClient, provider: Any) -> None:
    client.app.dependency_overrides[framework_routes.get_ai_provider] = lambda: lambda: provider  # type: ignore[attr-defined]


def _pending(engine: Engine) -> int:
    with Session(engine) as session:
        return (
            session.scalar(
                select(func.count()).select_from(Mapping).where(Mapping.status == "pending")
            )
            or 0
        )


BODY = {"checkRef": "maester:MT.1007", "framework": "nist-csf-2", "consent": True}
DE_CM_03 = {
    "mappings": [
        {
            "controlRef": "DE.CM-03",
            "rationale": "MFA prompts are part of monitored sign-in activity.",
            "excerpt": "Personnel activity and technology usage are monitored",
        }
    ]
}


def test_api_suggestion_to_approval_is_ledgered(api: TestClient, engine: Engine) -> None:
    provider = FakeProvider(responses=[DE_CM_03])
    _use(api, provider)
    response = api.post("/api/mappings/suggestions", json=BODY)
    assert response.status_code == 200, response.text
    [row] = response.json()["created"]
    assert (row["status"], row["origin"], row["controlRef"]) == (
        "pending",
        "ai_suggested",
        "DE.CM-03",
    )
    assert row["suggestedBy"] == "fake:fake-model"
    assert row["citationExcerpt"] == "Personnel activity and technology usage are monitored"
    # Pending mappings don't count until approved, and suggestions aren't ledgered.
    with Session(engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(LedgerEntry)
                .where(LedgerEntry.entry_type == "mapping.decided")
            )
            == 0
        )
    # Only the check and the framework's public text were sent.
    sent = json.loads(provider.requests[0].input_text)
    assert set(sent) == {"check", "framework", "controls"} and len(sent["controls"]) == 106

    approved = api.post(f"/api/mappings/{row['id']}/decision", json={"decision": "approve"})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    entry = api.get("/api/ledger", params={"entryType": "mapping.decided"}).json()["entries"][0]
    assert entry["payload"]["origin"] == "ai_suggested"
    assert entry["payload"]["suggestedBy"] == "fake:fake-model"
    assert entry["payload"]["citationExcerptSha256"]


def test_api_invalid_excerpt_saves_nothing(api: TestClient, engine: Engine) -> None:
    bad = {"mappings": [{**DE_CM_03["mappings"][0], "excerpt": "made-up words"}]}
    _use(api, FakeProvider(responses=[bad]))
    response = api.post("/api/mappings/suggestions", json=BODY)
    assert response.status_code == 422 and "Nothing was saved" in response.json()["detail"]
    assert _pending(engine) == 0


@pytest.mark.parametrize(
    ("scripted", "message"), [("refusal", "declined"), ("timeout", "timed out")]
)
def test_api_refusal_and_timeout(
    api: TestClient, engine: Engine, scripted: str, message: str
) -> None:
    _use(api, FakeProvider(responses=[scripted]))
    response = api.post("/api/mappings/suggestions", json=BODY)
    assert response.status_code == 502 and message in response.json()["detail"]
    assert _pending(engine) == 0


def test_api_requires_consent_before_calling_the_provider(api: TestClient) -> None:
    provider = FakeProvider(responses=[DE_CM_03])
    _use(api, provider)
    response = api.post("/api/mappings/suggestions", json={**BODY, "consent": False})
    assert response.status_code == 422 and "consent" in response.json()["detail"]
    assert provider.requests == []


def test_api_refuses_ids_only_frameworks(api: TestClient) -> None:
    provider = FakeProvider(responses=[DE_CM_03])
    _use(api, provider)
    response = api.post("/api/mappings/suggestions", json={**BODY, "framework": "iso-27001-2022"})
    assert response.status_code == 422 and "IDs only" in response.json()["detail"]
    assert provider.requests == []


def test_api_with_the_provider_off(api: TestClient) -> None:
    assert api.get("/api/ai").json()["enabled"] is False
    response = api.post("/api/mappings/suggestions", json=BODY)
    assert response.status_code == 409 and "ADJ_AI_PROVIDER" in response.json()["detail"]


def test_api_skips_pairs_that_already_exist(api: TestClient, engine: Engine) -> None:
    _use(api, FakeProvider(responses=[VALID]))
    response = api.post("/api/mappings/suggestions", json=BODY)
    assert response.status_code == 200
    assert response.json()["created"] == [] and response.json()["alreadyMapped"] == ["PR.AA-03"]
    assert _pending(engine) == 0
