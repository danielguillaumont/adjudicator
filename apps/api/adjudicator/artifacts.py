"""Content-addressed storage for raw files under ``<data_dir>/artifacts``.

Files are named by their SHA-256, written atomically and made owner-only
(0600 where the platform supports it). Raw artifacts are never served by the
API; they exist so a run can be re-parsed and so exports can prove hashes.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from adjudicator.models import Artifact

ARTIFACT_DIR = "artifacts"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def relative_path(sha256: str) -> str:
    return f"{ARTIFACT_DIR}/{sha256[:2]}/{sha256}"


def write_blob(data_dir: Path, data: bytes) -> tuple[str, str]:
    """Store ``data`` once; return ``(sha256, path relative to data_dir)``."""
    digest = sha256_hex(data)
    rel = relative_path(digest)
    target = data_dir / rel
    if target.exists() and sha256_hex(target.read_bytes()) == digest:
        return digest, rel
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".incoming-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return digest, rel


def read_blob(data_dir: Path, artifact: Artifact) -> bytes:
    """Read an artifact back and verify its hash."""
    data = (data_dir / artifact.storage_path).read_bytes()
    if sha256_hex(data) != artifact.sha256:
        raise ValueError(f"Artifact {artifact.sha256[:12]} does not match its hash.")
    return data


def store_artifact(session: Session, data_dir: Path, data: bytes, media_type: str) -> Artifact:
    """Write the file and return its Artifact row (existing or new, not committed)."""
    digest, rel = write_blob(data_dir, data)
    artifact = session.get(Artifact, digest)
    if artifact is None:
        artifact = Artifact(sha256=digest, media_type=media_type, size=len(data), storage_path=rel)
        session.add(artifact)
    return artifact
