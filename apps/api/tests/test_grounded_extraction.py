import pytest

from adjudicator.grounded_extraction import (
    FakeProvider,
    GroundingError,
    ModelRequest,
    ProviderFailure,
    require_excerpt,
)

REQUEST = ModelRequest("instructions", "source", {"type": "object"}, "test")


def test_excerpt_must_be_verbatim() -> None:
    require_excerpt("Require MFA for all users.", "MFA for all users")
    with pytest.raises(GroundingError):
        require_excerpt("Require MFA for all users.", "MFA for every user")
    with pytest.raises(GroundingError):
        require_excerpt("Require MFA", "   ")


def test_fake_provider_returns_scripted_responses_in_order() -> None:
    provider = FakeProvider([{"a": 1}, lambda req: {"echo": req.schema_name}])
    assert provider.complete_json(REQUEST) == {"a": 1}
    assert provider.complete_json(REQUEST) == {"echo": "test"}
    with pytest.raises(ProviderFailure, match="no scripted response"):
        provider.complete_json(REQUEST)
    assert len(provider.requests) == 3


@pytest.mark.parametrize(
    ("script", "message"),
    [("refusal", "declined"), ("timeout", "timed out"), ("invalid", "invalid JSON")],
)
def test_fake_provider_failures_are_safe_messages(script: str, message: str) -> None:
    with pytest.raises(ProviderFailure, match=message):
        FakeProvider([script]).complete_json(REQUEST)
