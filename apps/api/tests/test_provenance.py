import hashlib

import pytest
from hypothesis import given
from hypothesis import strategies as st

from adjudicator import provenance

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(),
    lambda children: st.lists(children) | st.dictionaries(st.text(), children),
    max_leaves=20,
)


def test_sha256_matches_hashlib() -> None:
    assert provenance.sha256_bytes(b"abc") == hashlib.sha256(b"abc").hexdigest()
    assert provenance.sha256_text("é") == hashlib.sha256("é".encode()).hexdigest()
    assert provenance.sha256_chunks([b"a", b"bc"]) == provenance.sha256_bytes(b"abc")


def test_canonical_json_is_order_independent() -> None:
    assert provenance.canonical_json({"b": 1, "a": [2, "é"]}) == '{"a":[2,"é"],"b":1}'
    assert provenance.fingerprint({"a": 1, "b": 2}) == provenance.fingerprint({"b": 2, "a": 1})


@pytest.mark.parametrize("value", [1.5, {"a": [0.1]}, {1: "x"}])
def test_canonical_json_rejects_unstable_values(value: object) -> None:
    with pytest.raises(TypeError):
        provenance.canonical_json(value)


@given(json_values)
def test_fingerprint_is_deterministic(value: object) -> None:
    assert provenance.fingerprint(value) == provenance.fingerprint(value)
    assert provenance.is_sha256(provenance.fingerprint(value))


def test_is_sha256() -> None:
    assert provenance.is_sha256("a" * 64)
    assert not provenance.is_sha256("A" * 64)
    assert not provenance.is_sha256("a" * 63)
