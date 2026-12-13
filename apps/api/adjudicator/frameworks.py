"""Frameworks, controls and mappings in the database.

* ``sync_catalogs`` loads ``catalogs/`` into the database. It only adds and
  updates: it never deletes controls or mappings, and never changes the status
  of a mapping the owner has decided. A sync that changes anything is
  ledgered (``catalog.synced``) with the hash of every file, so the mapping set
  in force at any time is provable.
* ``import_owner_text`` attaches the owner's own licensed control text to an
  IDs-only framework. It stays local.
* ``decide_mapping`` and ``add_owner_mapping`` are the only ways a mapping's
  status changes. Both append ``mapping.decided`` to the ledger.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.catalogs import Catalog, CatalogBundle, CuratedMapping, auto_mappings, check_tool
from adjudicator.mapping_suggestions import Suggestion
from adjudicator.models import Check, Control, Framework, Mapping, utcnow

SYNC_ACTOR: Final = "catalog sync"
MAX_OWNER_TEXT_FILE: Final = 5 * 1024 * 1024
MAX_OWNER_TEXT: Final = 20_000
MAX_NOTE: Final = 500
MAX_OWNER_RATIONALE: Final = 300

Decision = Literal["approve", "reject"]
_STATUS_FOR: Final[dict[str, str]] = {"approve": "approved", "reject": "rejected"}


class MappingProblem(ValueError):
    """A mapping request can't be carried out. The message says why and what to do."""


class OwnerTextProblem(ValueError):
    """An owner text file can't be imported. The message says why."""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ catalog sync


@dataclass
class SyncReport:
    fingerprint: str
    frameworks_added: int = 0
    frameworks_updated: int = 0
    controls_added: int = 0
    controls_updated: int = 0
    checks_added: int = 0
    mappings_added: int = 0
    mappings_updated: int = 0
    ledger_seq: int | None = None
    frameworks: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return any(
            (
                self.frameworks_added,
                self.frameworks_updated,
                self.controls_added,
                self.controls_updated,
                self.checks_added,
                self.mappings_added,
                self.mappings_updated,
            )
        )

    def message(self) -> str:
        if not self.changed:
            return f"Catalogs are up to date ({len(self.frameworks)} frameworks)."
        return (
            f"Catalogs synced: {self.frameworks_added} frameworks added, "
            f"{self.frameworks_updated} updated; {self.controls_added} controls added, "
            f"{self.controls_updated} updated; {self.mappings_added} mappings added, "
            f"{self.mappings_updated} updated."
        )


def _sync_framework(session: Session, catalog: Catalog, report: SyncReport) -> Framework:
    framework = session.scalar(select(Framework).where(Framework.key == catalog.key))
    values = {
        "name": catalog.name,
        "version": catalog.version,
        "licence": catalog.licence,
        "source": catalog.source,
        "text_included": catalog.text_included,
        "catalog_sha256": catalog.sha256,
    }
    if framework is None:
        framework = Framework(key=catalog.key, **values)
        session.add(framework)
        session.flush()
        report.frameworks_added += 1
    elif any(getattr(framework, k) != v for k, v in values.items()):
        for key, value in values.items():
            setattr(framework, key, value)
        report.frameworks_updated += 1

    existing = {
        c.ref: c
        for c in session.scalars(select(Control).where(Control.framework_id == framework.id))
    }
    for position, item in enumerate(catalog.controls):
        text = item.text if catalog.text_included else None
        control = existing.get(item.ref)
        wanted = (item.title, item.family, text, position)
        if control is None:
            session.add(
                Control(
                    framework_id=framework.id,
                    ref=item.ref,
                    title=item.title,
                    family=item.family,
                    text=text,
                    position=position,
                )
            )
            report.controls_added += 1
        elif (control.title, control.family, control.text, control.position) != wanted:
            control.title, control.family, control.text, control.position = wanted
            report.controls_updated += 1
    return framework


def _ensure_checks(session: Session, rows: Sequence[CuratedMapping], titles: dict[str, str]) -> int:
    refs = sorted({row.check_ref for row in rows})
    known = set(session.scalars(select(Check.check_ref).where(Check.check_ref.in_(refs))))
    added = 0
    for ref in refs:
        if ref not in known:
            # A placeholder until a run is imported; the importer sets the real title.
            session.add(
                Check(
                    check_ref=ref, tool=check_tool(ref), title=titles.get(ref, ref.split(":", 1)[1])
                )
            )
            added += 1
    return added


def sync_catalogs(
    session: Session, bundle: CatalogBundle, *, data_dir: Path, actor: str = SYNC_ACTOR
) -> SyncReport:
    report = SyncReport(fingerprint=bundle.fingerprint)
    frameworks: dict[str, Framework] = {}
    for catalog in bundle.catalogs:
        frameworks[catalog.key] = _sync_framework(session, catalog, report)
        report.frameworks.append(catalog.key)
    session.flush()

    wanted: list[tuple[str, CuratedMapping]] = []
    titles: dict[str, str] = {}
    for catalog in bundle.catalogs:
        for row in auto_mappings(catalog):
            wanted.append((catalog.key, row))
            control = catalog.control(row.control_ref)
            if control is not None:
                titles[row.check_ref] = control.title[:300]
    for mapping_file in bundle.mapping_files:
        wanted.extend((mapping_file.framework, row) for row in mapping_file.mappings)

    report.checks_added = _ensure_checks(session, [row for _, row in wanted], titles)
    session.flush()

    controls = {
        (key, c.ref): c.id
        for key, framework in frameworks.items()
        for c in session.scalars(select(Control).where(Control.framework_id == framework.id))
    }
    existing = {(m.check_ref, m.control_id): m for m in session.scalars(select(Mapping))}
    for framework_key, row in wanted:
        control_id = controls[(framework_key, row.control_ref)]
        mapping = existing.get((row.check_ref, control_id))
        if mapping is None:
            mapping = Mapping(
                check_ref=row.check_ref,
                control_id=control_id,
                origin="curated",
                status="approved",
                rationale=row.rationale,
            )
            session.add(mapping)
            existing[(row.check_ref, control_id)] = mapping
            report.mappings_added += 1
        elif mapping.origin == "curated" and mapping.rationale != row.rationale:
            # Never touches status: an owner's rejection of a curated mapping sticks.
            mapping.rationale = row.rationale
            report.mappings_updated += 1

    if report.changed:
        entry = ledger.append(
            session,
            entry_type="catalog.synced",
            actor=actor,
            data_dir=data_dir,
            payload={
                "fingerprint": bundle.fingerprint,
                "catalogs": [
                    {
                        "key": c.key,
                        "version": c.version,
                        "file": c.file_name,
                        "sha256": c.sha256,
                        "textIncluded": c.text_included,
                        "controls": len(c.controls),
                    }
                    for c in bundle.catalogs
                ],
                "mappingFiles": [
                    {
                        "file": m.file_name,
                        "framework": m.framework,
                        "sha256": m.sha256,
                        "mappings": len(m.mappings),
                    }
                    for m in bundle.mapping_files
                ],
                "changes": {
                    "frameworksAdded": report.frameworks_added,
                    "frameworksUpdated": report.frameworks_updated,
                    "controlsAdded": report.controls_added,
                    "controlsUpdated": report.controls_updated,
                    "checksAdded": report.checks_added,
                    "mappingsAdded": report.mappings_added,
                    "mappingsUpdated": report.mappings_updated,
                },
            },
        )
        report.ledger_seq = entry.seq
    session.commit()
    _rederive(session, data_dir=data_dir, actor=actor)
    return report


# ------------------------------------------------------------------ owner text


def parse_owner_text(raw: bytes, file_name: str) -> dict[str, str]:
    """Read ``ref,text`` CSV (with a header row) or a JSON object ``{ref: text}``."""
    if len(raw) > MAX_OWNER_TEXT_FILE:
        raise OwnerTextProblem(
            f"The file is larger than {MAX_OWNER_TEXT_FILE // (1024 * 1024)} MB."
        )
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise OwnerTextProblem(
            "The file isn't UTF-8 text. Save it as UTF-8 and try again."
        ) from None
    rows: dict[str, str] = {}
    if file_name.lower().endswith(".json"):
        try:
            data: Any = json.loads(content)
        except ValueError:
            raise OwnerTextProblem("The file isn't valid JSON.") from None
        if not isinstance(data, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in data.items()
        ):
            raise OwnerTextProblem('The JSON must be one object of "ref": "text" pairs.')
        rows = {k.strip(): v.strip() for k, v in data.items()}
    elif file_name.lower().endswith(".csv"):
        reader = csv.DictReader(io.StringIO(content))
        if reader.fieldnames is None or {"ref", "text"} - {
            f.strip().lower() for f in reader.fieldnames
        }:
            raise OwnerTextProblem("The CSV needs a header row with the columns ref and text.")
        for row in reader:
            normalised = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
            if normalised["ref"].strip():
                rows[normalised["ref"].strip()] = normalised["text"].strip()
    else:
        raise OwnerTextProblem("Use a .csv file (columns ref,text) or a .json object.")
    if not rows:
        raise OwnerTextProblem("The file has no rows.")
    too_long = [ref for ref, text in rows.items() if len(text) > MAX_OWNER_TEXT]
    if too_long:
        raise OwnerTextProblem(
            f"The text for {too_long[0]} is longer than {MAX_OWNER_TEXT} characters."
        )
    return rows


@dataclass(frozen=True)
class OwnerTextReport:
    framework: str
    updated: int
    unknown_refs: tuple[str, ...]


def import_owner_text(
    session: Session, framework_key: str, rows: dict[str, str]
) -> OwnerTextReport:
    framework = session.scalar(select(Framework).where(Framework.key == framework_key))
    if framework is None:
        raise OwnerTextProblem(
            f"No framework {framework_key!r}. Run `adj catalog list` to see the keys."
        )
    if framework.text_included:
        raise OwnerTextProblem(f"{framework.name} already ships with its full text.")
    controls = {
        c.ref: c
        for c in session.scalars(select(Control).where(Control.framework_id == framework.id))
    }
    unknown = tuple(sorted(ref for ref in rows if ref not in controls))
    now = utcnow()
    updated = 0
    for ref, text in rows.items():
        control = controls.get(ref)
        if control is not None:
            control.owner_text = text or None
            control.owner_text_imported_at = now if text else None
            updated += 1
    session.commit()
    return OwnerTextReport(framework=framework_key, updated=updated, unknown_refs=unknown)


# ------------------------------------------------------------------ decisions


def _payload(mapping: Mapping, framework_key: str, control_ref: str) -> dict[str, Any]:
    return {
        "mappingId": str(mapping.id),
        "checkRef": mapping.check_ref,
        "framework": framework_key,
        "controlRef": control_ref,
        "origin": mapping.origin,
        "rationaleSha256": _sha256(mapping.rationale),
        "citationExcerptSha256": _sha256(mapping.citation_excerpt)
        if mapping.citation_excerpt
        else None,
        "suggestedBy": mapping.suggested_by,
    }


def _clean_note(note: str | None) -> str | None:
    if note is None or not note.strip():
        return None
    if len(note) > MAX_NOTE:
        raise MappingProblem(f"Keep the note under {MAX_NOTE} characters.")
    return note.strip()


def _rederive(session: Session, *, data_dir: Path, actor: str) -> None:
    """Approved mappings changed: bring derived mappings (crosswalks, v3 M5) in line."""
    from adjudicator.models import CrosswalkPair
    from adjudicator.oscal_store import derive_mappings

    if session.scalar(select(CrosswalkPair.id).limit(1)) is not None:
        derive_mappings(session, data_dir=data_dir, actor=actor)


def decide_mapping(
    session: Session,
    mapping_id: uuid.UUID,
    *,
    decision: Decision,
    actor: str,
    data_dir: Path,
    note: str | None = None,
) -> Mapping:
    mapping = session.get(Mapping, mapping_id)
    if mapping is None:
        raise LookupError("No such mapping.")
    if decision not in _STATUS_FOR:
        raise MappingProblem("The decision must be approve or reject.")
    new_status = _STATUS_FOR[decision]
    if mapping.status == new_status:
        raise MappingProblem(f"This mapping is already {new_status}.")
    clean_note = _clean_note(note)
    previous = mapping.status
    control = mapping.control
    mapping.status = new_status
    mapping.decided_at = utcnow()
    mapping.decided_by = actor
    mapping.decision_note = clean_note
    payload = _payload(mapping, control.framework.key, control.ref)
    payload.update(
        {
            "decision": decision,
            "previousStatus": previous,
            "status": new_status,
            "noteSha256": _sha256(clean_note) if clean_note else None,
        }
    )
    ledger.append(
        session, entry_type="mapping.decided", payload=payload, actor=actor, data_dir=data_dir
    )
    session.commit()
    _rederive(session, data_dir=data_dir, actor=actor)
    return mapping


def _control(session: Session, framework_key: str, control_ref: str) -> Control:
    control = session.scalar(
        select(Control)
        .join(Framework)
        .where(Framework.key == framework_key, Control.ref == control_ref)
    )
    if control is None:
        raise MappingProblem(f"{framework_key} has no control {control_ref!r}.")
    return control


def add_owner_mapping(
    session: Session,
    *,
    check_ref: str,
    framework_key: str,
    control_ref: str,
    rationale: str,
    actor: str,
    data_dir: Path,
) -> Mapping:
    rationale = rationale.strip()
    if not rationale:
        raise MappingProblem("Say in one line why this check is evidence for the control.")
    if len(rationale) > MAX_OWNER_RATIONALE:
        raise MappingProblem(f"Keep the rationale under {MAX_OWNER_RATIONALE} characters.")
    if session.get(Check, check_ref) is None:
        raise MappingProblem(f"No check {check_ref!r} is known yet. Import a run that includes it.")
    control = _control(session, framework_key, control_ref)
    duplicate = session.scalar(
        select(Mapping).where(Mapping.check_ref == check_ref, Mapping.control_id == control.id)
    )
    if duplicate is not None:
        raise MappingProblem(
            f"{check_ref} is already mapped to {control_ref} ({duplicate.status})."
        )
    mapping = Mapping(
        check_ref=check_ref,
        control_id=control.id,
        origin="owner",
        status="approved",
        rationale=rationale,
        decided_at=utcnow(),
        decided_by=actor,
    )
    session.add(mapping)
    session.flush()
    payload = _payload(mapping, framework_key, control_ref)
    payload.update(
        {"decision": "approve", "previousStatus": None, "status": "approved", "noteSha256": None}
    )
    ledger.append(
        session, entry_type="mapping.decided", payload=payload, actor=actor, data_dir=data_dir
    )
    session.commit()
    _rederive(session, data_dir=data_dir, actor=actor)
    return mapping


@dataclass(frozen=True)
class StoredSuggestions:
    created: tuple[Mapping, ...]
    already_mapped: tuple[str, ...]


def store_suggestions(
    session: Session,
    *,
    check_ref: str,
    framework_key: str,
    suggestions: Sequence[Suggestion],
    suggested_by: str,
) -> StoredSuggestions:
    """Save validated suggestions as ``pending``. Pairs that already exist are left alone."""
    created: list[Mapping] = []
    skipped: list[str] = []
    for suggestion in suggestions:
        control = _control(session, framework_key, suggestion.control_ref)
        exists = session.scalar(
            select(Mapping.id).where(
                Mapping.check_ref == check_ref, Mapping.control_id == control.id
            )
        )
        if exists is not None:
            skipped.append(suggestion.control_ref)
            continue
        mapping = Mapping(
            check_ref=check_ref,
            control_id=control.id,
            origin="ai_suggested",
            status="pending",
            rationale=suggestion.rationale,
            citation_excerpt=suggestion.excerpt,
            suggested_by=suggested_by[:200],
        )
        session.add(mapping)
        created.append(mapping)
    session.commit()
    return StoredSuggestions(tuple(created), tuple(skipped))
