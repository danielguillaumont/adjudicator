#!/usr/bin/env python3
"""Verify an Adjudicator writ (evidence pack) offline.

Usage:
    python verify.py WRIT.zip [--key-id KEY_ID]

Needs Python 3.10+ and the ``cryptography`` package (``pip install cryptography``),
nothing else. This file is copied into every writ as ``verify.py`` and is the
same code ``adj verify`` runs. It must import only the standard library and
``cryptography``.

What it checks, stopping at the first problem and naming the file:

1. The zip is well formed: no duplicate, absolute or ``..`` paths.
2. ``manifest.json`` is signed by the Ed25519 key it carries. With
   ``--key-id`` the key must also be the one you expect. Get the ID from the
   tenant owner (``adj ledger key``), not from the writ itself.
3. Every file is listed in the manifest with its SHA-256, and nothing else is in
   the zip.
4. ``ledger/entries.jsonl`` is an unbroken, signed hash chain from entry 1 to the
   head recorded in the manifest. Entries for other tenants are sealed: their
   hash and signature are checked, but their contents are not included.
5. Every run, document, ruling and exception in the writ matches the ledger
   entry that recorded it.

Exit code 0 means verified, 1 means it failed, 2 means usage or I/O error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

FORMAT = "adjudicator-writ/1"
MANIFEST = "manifest.json"
ENTRIES = "ledger/entries.jsonl"
PUBLIC_KEY = "ledger/public-key.pem"
INDEXES = ("runs.json", "documents.json", "rulings.json", "exceptions.json")
GENESIS_HASH = "0" * 64
MAX_MEMBER_BYTES = 512 * 1024 * 1024
MAX_MEMBERS = 100_000


class WritProblem(Exception):
    """The writ failed verification. The message names the file and the problem."""


@dataclass
class Report:
    ok: bool
    message: str
    notes: list[str] = field(default_factory=list)


def canonical_bytes(value: Any) -> bytes:
    """The same canonical JSON as the ledger: sorted keys, no whitespace, UTF-8."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def key_id(key: Ed25519PublicKey) -> str:
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return sha256_hex(raw)[:16]


def signature_ok(key: Ed25519PublicKey, signature_hex: object, message: bytes) -> bool:
    if not isinstance(signature_hex, str):
        return False
    try:
        key.verify(bytes.fromhex(signature_hex), message)
    except (InvalidSignature, ValueError):
        return False
    return True


def _json(name: str, data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WritProblem(f"{name}: not valid JSON ({error}).") from None


def _members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise WritProblem(
            f"The zip has {len(infos)} files; a writ never has more than {MAX_MEMBERS}."
        )
    members: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        name = info.filename
        if info.is_dir():
            continue
        path = PurePosixPath(name)
        if "\\" in name or path.is_absolute() or ".." in path.parts or name.startswith("/"):
            raise WritProblem(f"{name}: unsafe path in the zip.")
        if name in members:
            raise WritProblem(f"{name}: appears more than once in the zip.")
        if info.file_size > MAX_MEMBER_BYTES:
            raise WritProblem(f"{name}: larger than {MAX_MEMBER_BYTES // (1024 * 1024)} MB.")
        members[name] = info
    return members


def _read(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    try:
        return archive.read(info)
    except (zipfile.BadZipFile, OSError) as error:
        raise WritProblem(f"{info.filename}: can't be read from the zip ({error}).") from None


def _check_manifest(manifest: Any) -> tuple[dict[str, Any], Ed25519PublicKey]:
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise WritProblem(f"{MANIFEST}: not an Adjudicator writ manifest (format {FORMAT}).")
    public = manifest.get("publicKey")
    if not isinstance(public, dict) or not isinstance(public.get("pem"), str):
        raise WritProblem(f"{MANIFEST}: the public key is missing.")
    try:
        key = serialization.load_pem_public_key(public["pem"].encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise WritProblem(f"{MANIFEST}: the public key can't be read.") from None
    if not isinstance(key, Ed25519PublicKey):
        raise WritProblem(f"{MANIFEST}: the public key is not an Ed25519 key.")
    if public.get("keyId") != key_id(key):
        raise WritProblem(f"{MANIFEST}: the key ID doesn't match the public key.")
    unsigned = {k: v for k, v in manifest.items() if k != "signature"}
    if not signature_ok(key, manifest.get("signature"), canonical_bytes(unsigned)):
        raise WritProblem(
            f"{MANIFEST}: the signature doesn't match its contents "
            "(the manifest was changed after it was signed)."
        )
    return manifest, key


def _check_files(
    archive: zipfile.ZipFile, members: dict[str, zipfile.ZipInfo], manifest: dict[str, Any]
) -> dict[str, bytes]:
    listed = manifest.get("files")
    if not isinstance(listed, list):
        raise WritProblem(f"{MANIFEST}: the file list is missing.")
    contents: dict[str, bytes] = {}
    for item in listed:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise WritProblem(f"{MANIFEST}: a file entry is malformed.")
        name = item["path"]
        if name in contents:
            raise WritProblem(f"{name}: listed twice in the manifest.")
        info = members.get(name)
        if info is None:
            raise WritProblem(f"{name}: listed in the manifest but missing from the zip.")
        data = _read(archive, info)
        if len(data) != item.get("bytes") or sha256_hex(data) != item.get("sha256"):
            raise WritProblem(
                f"{name}: its contents changed (the SHA-256 doesn't match the manifest)."
            )
        contents[name] = data
    for name in members:
        if name != MANIFEST and name not in contents:
            raise WritProblem(f"{name}: in the zip but not listed in the manifest.")
    return contents


def _entry_hash(entry: dict[str, Any]) -> str:
    body = {
        "seq": entry["seq"],
        "tenantId": entry["tenantId"],
        "type": entry["type"],
        "actor": entry["actor"],
        "createdAt": entry["createdAt"],
        "payloadSha256": entry["payloadSha256"],
    }
    return sha256_hex(entry["prevHash"].encode("ascii") + canonical_bytes(body))


def _check_ledger(
    data: bytes, manifest: dict[str, Any], key: Ed25519PublicKey
) -> dict[int, dict[str, Any]]:
    """Walk the chain from entry 1; return the full (unsealed) entries by seq."""
    ledger = manifest.get("ledger")
    if not isinstance(ledger, dict):
        raise WritProblem(f"{MANIFEST}: the ledger range is missing.")
    full: dict[int, dict[str, Any]] = {}
    expected_seq, expected_prev = 1, GENESIS_HASH
    for number, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        entry = _json(f"{ENTRIES} line {number}", line.encode("utf-8"))
        where = f"{ENTRIES}: entry {entry.get('seq') if isinstance(entry, dict) else '?'}"
        if not isinstance(entry, dict) or entry.get("seq") != expected_seq:
            raise WritProblem(f"{ENTRIES}: line {number} should be entry {expected_seq}.")
        if entry.get("prevHash") != expected_prev:
            raise WritProblem(f"{where}: its link to the previous entry is broken.")
        if not entry.get("sealed"):
            try:
                if sha256_hex(canonical_bytes(entry["payload"])) != entry["payloadSha256"]:
                    raise WritProblem(f"{where}: the payload was changed after it was recorded.")
                if _entry_hash(entry) != entry.get("entryHash"):
                    raise WritProblem(f"{where}: the entry hash doesn't match its contents.")
            except (KeyError, TypeError, AttributeError):
                raise WritProblem(f"{where}: the entry is incomplete.") from None
            full[expected_seq] = entry
        entry_hash = entry.get("entryHash")
        if not isinstance(entry_hash, str) or not signature_ok(
            key, entry.get("signature"), entry_hash.encode("ascii")
        ):
            raise WritProblem(f"{where}: the signature is invalid (not made by this key).")
        expected_prev = entry_hash
        expected_seq += 1
    head_seq = expected_seq - 1
    if head_seq != ledger.get("headSeq") or expected_prev != ledger.get("headHash"):
        raise WritProblem(
            f"{ENTRIES}: the chain ends at entry {head_seq}, not at the head the manifest records "
            f"(entry {ledger.get('headSeq')})."
        )
    return full


def _ledgered(
    full: dict[int, dict[str, Any]], seq: object, entry_type: str, where: str
) -> dict[str, Any]:
    entry = full.get(seq) if isinstance(seq, int) else None
    if entry is None or entry.get("type") != entry_type:
        raise WritProblem(f"{where}: not backed by a {entry_type} entry in the ledger.")
    payload = entry["payload"]
    if not isinstance(payload, dict):
        raise WritProblem(f"{where}: the ledger entry has no payload.")
    return payload


def _check_indexes(
    contents: dict[str, bytes], full: dict[int, dict[str, Any]], tenant_id: object
) -> list[str]:
    notes: list[str] = []
    for name in INDEXES:
        if name not in contents:
            raise WritProblem(f"{name}: missing from the writ.")
    for full_entry in full.values():
        if full_entry.get("tenantId") not in (None, tenant_id):
            raise WritProblem(
                f"{ENTRIES}: entry {full_entry['seq']} belongs to another tenant but isn't sealed."
            )

    for i, run in enumerate(_json("runs.json", contents["runs.json"])):
        where = f"runs.json item {i + 1}"
        payload = _ledgered(full, run.get("ledgerSeq"), "run.imported", where)
        if payload.get("runId") != run.get("runId") or payload.get("artifactSha256") != run.get(
            "artifactSha256"
        ):
            raise WritProblem(f"{where}: doesn't match ledger entry {run.get('ledgerSeq')}.")
        raw = run.get("rawPath")
        if raw is not None and sha256_hex(contents.get(raw, b"")) != run.get("artifactSha256"):
            raise WritProblem(f"{raw}: doesn't match the run's recorded artifact hash.")

    for i, doc in enumerate(_json("documents.json", contents["documents.json"])):
        where = f"documents.json item {i + 1}"
        payload = _ledgered(full, doc.get("ledgerSeq"), "document.added", where)
        path = doc.get("path")
        if payload.get("artifactSha256") != doc.get("artifactSha256") or path not in contents:
            raise WritProblem(f"{where}: doesn't match ledger entry {doc.get('ledgerSeq')}.")
        if sha256_hex(contents[path]) != payload["artifactSha256"]:
            raise WritProblem(f"{path}: doesn't match the hash recorded in the ledger.")

    texts = (
        ("rulings.json", "ruling.recorded", "rulingId", (("note", "noteSha256"),)),
        (
            "exceptions.json",
            "exception.created",
            "exceptionId",
            (("justification", "justificationSha256"), ("ownerName", "ownerNameSha256")),
        ),
    )
    for name, entry_type, id_field, fields in texts:
        for i, item in enumerate(_json(name, contents[name])):
            where = f"{name} item {i + 1}"
            payload = _ledgered(full, item.get("ledgerSeq"), entry_type, where)
            if payload.get(id_field) != item.get(id_field):
                raise WritProblem(f"{where}: doesn't match ledger entry {item.get('ledgerSeq')}.")
            for text_field, hash_field in fields:
                if item.get(f"{text_field}Redacted"):
                    notes.append(f"{where}: {text_field} is redacted, so its hash isn't compared.")
                    continue
                text = item.get(text_field)
                if not isinstance(text, str) or sha256_hex(text.encode("utf-8")) != payload.get(
                    hash_field
                ):
                    raise WritProblem(f"{where}: the {text_field} differs from what was ledgered.")
    return notes


def verify_writ(path: Path, *, expected_key_id: str | None = None) -> Report:
    """Verify the writ at ``path``. Never raises for a bad writ; returns a report."""
    try:
        with zipfile.ZipFile(path) as archive:
            members = _members(archive)
            if MANIFEST not in members:
                raise WritProblem(f"{MANIFEST}: missing, so this is not a writ.")
            manifest, key = _check_manifest(_json(MANIFEST, _read(archive, members[MANIFEST])))
            if expected_key_id and key_id(key) != expected_key_id.strip().lower():
                raise WritProblem(
                    f"{MANIFEST}: signed by key {key_id(key)}, not the expected key "
                    f"{expected_key_id}."
                )
            contents = _check_files(archive, members, manifest)
            if PUBLIC_KEY not in contents or (
                contents[PUBLIC_KEY].decode("ascii", "replace").strip()
                != manifest["publicKey"]["pem"].strip()
            ):
                raise WritProblem(f"{PUBLIC_KEY}: doesn't match the key in the manifest.")
            if ENTRIES not in contents:
                raise WritProblem(f"{ENTRIES}: missing from the writ.")
            full = _check_ledger(contents[ENTRIES], manifest, key)
            tenant = manifest.get("tenant") or {}
            notes = _check_indexes(contents, full, tenant.get("id"))
    except WritProblem as problem:
        return Report(False, str(problem))
    except zipfile.BadZipFile:
        return Report(False, f"{path.name}: not a zip file, or the zip is damaged.")
    except (KeyError, TypeError, AttributeError, UnicodeDecodeError) as error:
        return Report(False, f"The writ is malformed ({type(error).__name__}: {error}).")

    ledger = manifest["ledger"]
    if not expected_key_id:
        notes.append(
            f"Signed by key {key_id(key)}. Pass --key-id with the ID the tenant owner gives you "
            "(adj ledger key) to prove it's their key."
        )
    message = (
        f"Writ verified: {len(contents)} files match the signed manifest; ledger entries 1 to "
        f"{ledger['headSeq']} form an unbroken signed chain (head {ledger['headHash'][:16]}); "
        f"key {key_id(key)}."
    )
    return Report(True, message, notes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify.py", description="Verify an Adjudicator writ (evidence pack) offline."
    )
    parser.add_argument("writ", type=Path, help="The writ .zip file.")
    parser.add_argument("--key-id", help="The signing key ID you expect (16 hex characters).")
    args = parser.parse_args(argv)
    if not args.writ.is_file():
        print(f"error: {args.writ} is not a file.", file=sys.stderr)
        return 2
    report = verify_writ(args.writ, expected_key_id=args.key_id)
    if report.ok:
        print(report.message)
        for note in report.notes:
            print(f"note: {note}")
        return 0
    print(f"Writ verification FAILED. {report.message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
