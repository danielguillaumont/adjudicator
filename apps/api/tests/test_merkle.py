"""Merkle tree, inclusion and consistency proofs (RFC 9162 §2.1), property-tested."""

from __future__ import annotations

import hashlib

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from adjudicator import merkle


def _leaves(n: int) -> list[bytes]:
    return [merkle.leaf_hash(hashlib.sha256(str(i).encode()).hexdigest()) for i in range(n)]


def _mth(leaves: list[bytes]) -> bytes:
    """The definition in §2.1.1, written independently of merkle.root."""
    if not leaves:
        return hashlib.sha256(b"").digest()
    if len(leaves) == 1:
        return leaves[0]
    k = 1 << ((len(leaves) - 1).bit_length() - 1)
    return hashlib.sha256(b"\x01" + _mth(leaves[:k]) + _mth(leaves[k:])).digest()


def test_leaf_and_node_are_domain_separated() -> None:
    h = "00" * 32
    assert merkle.leaf_hash(h) == hashlib.sha256(b"\x00" + bytes(32)).digest()
    a, b = merkle.leaf_hash(h), merkle.leaf_hash("11" * 32)
    assert merkle.node_hash(a, b) == hashlib.sha256(b"\x01" + a + b).digest()
    assert merkle.root([]) == hashlib.sha256(b"").digest()


@pytest.mark.parametrize("n", range(1, 40))
def test_root_matches_the_definition(n: int) -> None:
    assert merkle.root(_leaves(n)) == _mth(_leaves(n))


@pytest.mark.parametrize("n", range(1, 34))
def test_every_entry_proves_against_every_size_that_contains_it(n: int) -> None:
    leaves = _leaves(n)
    top = merkle.root(leaves)
    for i in range(n):
        proof = merkle.inclusion_proof(i, leaves)
        assert merkle.verify_inclusion(i, n, leaves[i], proof, top)
        assert len(proof) <= max(1, (n - 1).bit_length())


@pytest.mark.parametrize("second", range(2, 34))
def test_every_smaller_tree_is_consistent_with_every_bigger_one(second: int) -> None:
    leaves = _leaves(second)
    second_root = merkle.root(leaves)
    for first in range(1, second):
        proof = merkle.consistency_proof(first, leaves)
        assert merkle.verify_consistency(
            first, second, merkle.root(leaves[:first]), second_root, proof
        )


@settings(max_examples=200, deadline=None)
@given(
    n=st.integers(2, 70),
    index=st.integers(0, 69),
    which=st.integers(0, 10),
    flip=st.integers(0, 31),
)
def test_any_tampering_breaks_an_inclusion_proof(n: int, index: int, which: int, flip: int) -> None:
    index %= n
    leaves = _leaves(n)
    top = merkle.root(leaves)
    proof = merkle.inclusion_proof(index, leaves)

    def bumped(value: bytes) -> bytes:
        return value[:flip] + bytes([value[flip] ^ 0x01]) + value[flip + 1 :]

    assert not merkle.verify_inclusion(index, n, bumped(leaves[index]), proof, top)
    assert not merkle.verify_inclusion(index, n, leaves[index], proof, bumped(top))
    if proof:
        k = which % len(proof)
        assert not merkle.verify_inclusion(
            index, n, leaves[index], [*proof[:k], bumped(proof[k]), *proof[k + 1 :]], top
        )
        assert not merkle.verify_inclusion(index, n, leaves[index], proof[:-1], top)
    # Another entry's position doesn't verify. (The tree size isn't checked here: in RFC 9162
    # it's authenticated by the signed tree head, the checkpoint, together with the root.)
    assert not merkle.verify_inclusion((index + 1) % n, n, leaves[index], proof, top)


@settings(max_examples=200, deadline=None)
@given(second=st.integers(2, 70), first=st.integers(1, 69), flip=st.integers(0, 31))
def test_a_changed_history_fails_consistency(second: int, first: int, flip: int) -> None:
    first = 1 + (first - 1) % (second - 1)
    leaves = _leaves(second)
    proof = merkle.consistency_proof(first, leaves)
    old_root = merkle.root(leaves[:first])
    # Rewrite one of the first `first` entries: the new tree no longer extends the old one.
    changed = list(leaves)
    changed[flip % first] = merkle.leaf_hash("ab" * 32)
    assert not merkle.verify_consistency(first, second, old_root, merkle.root(changed), proof)
    forged = merkle.consistency_proof(first, changed)
    assert not merkle.verify_consistency(first, second, old_root, merkle.root(changed), forged)


def test_bad_arguments() -> None:
    leaves = _leaves(3)
    with pytest.raises(ValueError):
        merkle.inclusion_proof(3, leaves)
    with pytest.raises(ValueError):
        merkle.consistency_proof(3, leaves)
    assert not merkle.verify_inclusion(5, 3, leaves[0], [], merkle.root(leaves))
    assert not merkle.verify_consistency(2, 2, b"", b"", [b""])
    assert not merkle.verify_consistency(1, 3, b"", b"", [])


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8, 13, 31, 64, 100])
def test_tree_matches_the_plain_functions(n: int) -> None:
    leaves = _leaves(n)
    tree = merkle.Tree(leaves)
    assert tree.root() == merkle.root(leaves) and len(tree) == n
    for i in range(n):
        assert tree.inclusion_proof(i) == merkle.inclusion_proof(i, leaves)
    with pytest.raises(ValueError):
        tree.inclusion_proof(n)


def test_tree_is_fast_for_a_big_ledger() -> None:
    import time

    tree = merkle.Tree(_leaves(5000))
    started = time.perf_counter()
    top = tree.root()
    for i in range(0, 5000, 7):
        assert merkle.verify_inclusion(i, 5000, tree.leaves[i], tree.inclusion_proof(i), top)
    assert time.perf_counter() - started < 5
