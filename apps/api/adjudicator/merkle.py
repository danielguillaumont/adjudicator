"""Merkle tree over the ledger, as in RFC 9162 §2.1 (Certificate Transparency 2.0). Pure.

Leaves are ledger entry hashes, in sequence order. Hashing is SHA-256 with RFC 9162's
domain separation: a leaf is ``SHA-256(0x00 || entry_hash)`` and an interior node is
``SHA-256(0x01 || left || right)``. The tree's shape depends only on its size, so a root
for size ``n`` commits to exactly the first ``n`` entries.

- ``root(leaves)``: the Merkle Tree Hash (§2.1.1).
- ``inclusion_proof`` / ``verify_inclusion``: one entry is in a tree (§2.1.3).
- ``consistency_proof`` / ``verify_consistency``: a bigger tree extends a smaller one
  without changing it (§2.1.4).

Hashes are ``bytes``; ``hex()`` them for storage and APIs.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Final

LEAF_PREFIX: Final = b"\x00"
NODE_PREFIX: Final = b"\x01"


def _sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def leaf_hash(entry_hash_hex: str) -> bytes:
    """The leaf for a ledger entry, from its hex ``entry_hash``."""
    return _sha256(LEAF_PREFIX + bytes.fromhex(entry_hash_hex))


def node_hash(left: bytes, right: bytes) -> bytes:
    return _sha256(NODE_PREFIX + left + right)


def _split(n: int) -> int:
    """The largest power of two smaller than ``n`` (n > 1)."""
    k = 1
    while k * 2 < n:
        k *= 2
    return k


def root(leaves: Sequence[bytes]) -> bytes:
    """MTH(D_n) over leaf hashes (already prefixed with 0x00)."""
    n = len(leaves)
    if n == 0:
        return _sha256(b"")
    if n == 1:
        return leaves[0]
    k = _split(n)
    return node_hash(root(leaves[:k]), root(leaves[k:]))


def inclusion_proof(index: int, leaves: Sequence[bytes]) -> list[bytes]:
    """PATH(m, D_n): the audit path for leaf ``index``."""
    n = len(leaves)
    if not 0 <= index < n:
        raise ValueError("The entry isn't in this tree.")
    if n == 1:
        return []
    k = _split(n)
    if index < k:
        return [*inclusion_proof(index, leaves[:k]), root(leaves[k:])]
    return [*inclusion_proof(index - k, leaves[k:]), root(leaves[:k])]


def verify_inclusion(
    index: int, size: int, leaf: bytes, proof: Sequence[bytes], expected_root: bytes
) -> bool:
    """RFC 9162 §2.1.3.2."""
    if index >= size or index < 0:
        return False
    fn, sn = index, size - 1
    r = leaf
    for p in proof:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            r = node_hash(p, r)
            if not fn & 1:
                while not fn & 1 and fn != 0:
                    fn >>= 1
                    sn >>= 1
        else:
            r = node_hash(r, p)
        fn >>= 1
        sn >>= 1
    return sn == 0 and r == expected_root


def _subproof(m: int, leaves: Sequence[bytes], complete: bool) -> list[bytes]:
    n = len(leaves)
    if m == n:
        return [] if complete else [root(leaves)]
    k = _split(n)
    if m <= k:
        return [*_subproof(m, leaves[:k], complete), root(leaves[k:])]
    return [*_subproof(m - k, leaves[k:], False), root(leaves[:k])]


def consistency_proof(first: int, leaves: Sequence[bytes]) -> list[bytes]:
    """PROOF(m, D_n): the tree of size ``len(leaves)`` extends the one of size ``first``."""
    if not 0 < first < len(leaves):
        raise ValueError("A consistency proof needs 0 < first < second.")
    return _subproof(first, leaves, True)


def _is_power_of_two(value: int) -> bool:
    return value > 0 and value & (value - 1) == 0


def verify_consistency(
    first: int,
    second: int,
    first_root: bytes,
    second_root: bytes,
    proof: Sequence[bytes],
) -> bool:
    """RFC 9162 §2.1.4.2."""
    if not 0 < first < second or not proof:
        return False
    path = [first_root, *proof] if _is_power_of_two(first) else list(proof)
    fn, sn = first - 1, second - 1
    while fn & 1:
        fn >>= 1
        sn >>= 1
    fr = sr = path[0]
    for c in path[1:]:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            fr = node_hash(c, fr)
            sr = node_hash(c, sr)
            if not fn & 1:
                while not fn & 1 and fn != 0:
                    fn >>= 1
                    sn >>= 1
        else:
            sr = node_hash(sr, c)
        fn >>= 1
        sn >>= 1
    return fr == first_root and sr == second_root and sn == 0


class Tree:
    """A fixed tree with memoised subtree roots, for many proofs over the same leaves.

    ``inclusion_proof`` on a bare list recomputes subtree roots on every call; a writ
    needs one proof per entry, so this keeps each subtree's root once (O(n) roots in
    all, O(log n) per proof).
    """

    def __init__(self, leaves: Sequence[bytes]) -> None:
        self.leaves = list(leaves)
        self._roots: dict[tuple[int, int], bytes] = {}

    def __len__(self) -> int:
        return len(self.leaves)

    def root(self, lo: int = 0, hi: int | None = None) -> bytes:
        hi = len(self.leaves) if hi is None else hi
        n = hi - lo
        if n == 0:
            return _sha256(b"")
        if n == 1:
            return self.leaves[lo]
        key = (lo, hi)
        found = self._roots.get(key)
        if found is None:
            k = _split(n)
            found = node_hash(self.root(lo, lo + k), self.root(lo + k, hi))
            self._roots[key] = found
        return found

    def inclusion_proof(self, index: int) -> list[bytes]:
        """PATH(index, D_n), the same as ``inclusion_proof(index, leaves)``."""
        if not 0 <= index < len(self.leaves):
            raise ValueError("The entry isn't in this tree.")
        lo, hi = 0, len(self.leaves)
        siblings: list[bytes] = []
        while hi - lo > 1:
            k = _split(hi - lo)
            if index < lo + k:
                siblings.append(self.root(lo + k, hi))
                hi = lo + k
            else:
                siblings.append(self.root(lo, lo + k))
                lo += k
        return siblings[::-1]
