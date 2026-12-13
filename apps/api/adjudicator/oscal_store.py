"""Store imported OSCAL catalogs and crosswalks, and keep derived mappings current (v3 M5).

A derived mapping says: check C is evidence for control T, because C is approved for
control S and an imported crosswalk relates S to T (IR 8477 equal, equivalent, subset,
superset or intersects). Derived mappings are labelled ``derived`` everywhere, carry the
reason in their rationale, and are recomputed whenever the basis may have changed. A
person's decision on a derived mapping (approve or reject) is never overridden.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.catalogs import Catalog
from adjudicator.frameworks import SyncReport, _sync_framework
from adjudicator.models import Control, CrosswalkPair, Framework, Mapping
from adjudicator.oscal_import import DERIVING, Crosswalk, OscalProblem


def import_catalog(
    session: Session,
    catalog: Catalog,
    *,
    data_dir: Path,
    actor: str,
    reserved: set[str],
    profile_file: str | None = None,
    profile_sha256: str | None = None,
) -> tuple[Framework, SyncReport]:
    """Add or update a framework from an imported catalog. Shipped framework keys
    (``reserved``) can't be replaced. Commits and ledgers the import."""
    if catalog.key in reserved:
        raise OscalProblem(
            f"{catalog.key} is a framework that ships with Adjudicator; import under another key."
        )
    report = SyncReport(fingerprint=catalog.sha256)
    framework = _sync_framework(session, catalog, report)
    session.flush()
    ledger.append(
        session,
        entry_type="catalog.imported",
        actor=actor,
        data_dir=data_dir,
        payload={
            "framework": catalog.key,
            "name": catalog.name,
            "version": catalog.version,
            "file": catalog.file_name,
            "sha256": catalog.sha256,
            "profileFile": profile_file,
            "profileSha256": profile_sha256,
            "controls": len(catalog.controls),
            "changes": {
                "frameworksAdded": report.frameworks_added,
                "frameworksUpdated": report.frameworks_updated,
                "controlsAdded": report.controls_added,
                "controlsUpdated": report.controls_updated,
            },
        },
    )
    session.commit()
    return framework, report


@dataclass
class CrosswalkReport:
    pairs: int = 0
    added: int = 0
    unknown_sources: list[str] = field(default_factory=list)
    unknown_targets: list[str] = field(default_factory=list)
    derived: DeriveReport | None = None


def _controls(session: Session, framework_key: str) -> dict[str, Control]:
    framework = session.scalar(select(Framework).where(Framework.key == framework_key))
    if framework is None:
        raise OscalProblem(f"No framework {framework_key!r}. Import or sync it first.")
    return {
        c.ref: c
        for c in session.scalars(select(Control).where(Control.framework_id == framework.id))
    }


def import_crosswalk(
    session: Session,
    crosswalk: Crosswalk,
    *,
    file_name: str,
    sha256: str,
    data_dir: Path,
    actor: str,
) -> CrosswalkReport:
    """Store a crosswalk's pairs (idempotent), then recompute derived mappings. Commits."""
    sources = _controls(session, crosswalk.source_framework)
    targets = _controls(session, crosswalk.target_framework)
    report = CrosswalkReport(pairs=len(crosswalk.pairs))
    existing = {
        (p.source_control_id, p.target_control_id, p.relation)
        for p in session.scalars(
            select(CrosswalkPair).where(CrosswalkPair.crosswalk == crosswalk.name)
        )
    }
    for pair in crosswalk.pairs:
        source, target = sources.get(pair.source), targets.get(pair.target)
        if source is None:
            report.unknown_sources.append(pair.source)
            continue
        if target is None:
            report.unknown_targets.append(pair.target)
            continue
        key = (source.id, target.id, pair.relationship)
        if key in existing:
            continue
        existing.add(key)
        session.add(
            CrosswalkPair(
                crosswalk=crosswalk.name,
                source_control_id=source.id,
                target_control_id=target.id,
                relation=pair.relationship,
                file_sha256=sha256,
            )
        )
        report.added += 1
    if report.added == 0 and len(report.unknown_sources) + len(report.unknown_targets) == len(
        crosswalk.pairs
    ):
        raise OscalProblem(
            "None of the crosswalk's controls match these frameworks. Check the source and "
            f"target framework keys ({crosswalk.source_framework}, {crosswalk.target_framework})."
        )
    session.flush()
    ledger.append(
        session,
        entry_type="crosswalk.imported",
        actor=actor,
        data_dir=data_dir,
        payload={
            "crosswalk": crosswalk.name,
            "file": file_name,
            "sha256": sha256,
            "sourceFramework": crosswalk.source_framework,
            "targetFramework": crosswalk.target_framework,
            "pairs": report.pairs,
            "pairsAdded": report.added,
            "unknownSources": len(report.unknown_sources),
            "unknownTargets": len(report.unknown_targets),
        },
    )
    session.commit()
    report.derived = derive_mappings(session, data_dir=data_dir, actor=actor)
    return report


@dataclass
class DeriveReport:
    added: int = 0
    restored: int = 0
    withdrawn: int = 0
    ledger_seq: int | None = None

    @property
    def changed(self) -> bool:
        return bool(self.added or self.restored or self.withdrawn)


def _rationale(check: str, source: Control, target: Control, pair: CrosswalkPair) -> str:
    return (
        f"Derived: {check} is approved for {source.framework.key} {source.ref}, which "
        f"{pair.crosswalk!r} relates to {target.framework.key} {target.ref} "
        f"({pair.relation})."
    )


def derive_mappings(session: Session, *, data_dir: Path, actor: str) -> DeriveReport:
    """Bring derived mappings in line with approved mappings and crosswalks. Commits, and
    ledgers only when something changed."""
    pairs_by_source: dict[Any, list[CrosswalkPair]] = defaultdict(list)
    for pair in session.scalars(select(CrosswalkPair)):
        if pair.relation in DERIVING:
            pairs_by_source[pair.source_control_id].append(pair)

    # What should exist: (check, target control) -> rationale. Based only on mappings a
    # person or the curated catalogs approved, never on other derived mappings.
    wanted: dict[tuple[str, Any], str] = {}
    for mapping in session.scalars(
        select(Mapping).where(Mapping.status == "approved", Mapping.origin != "derived")
    ):
        for pair in pairs_by_source.get(mapping.control_id, []):
            key = (mapping.check_ref, pair.target_control_id)
            wanted.setdefault(
                key, _rationale(mapping.check_ref, mapping.control, pair.target, pair)
            )

    report = DeriveReport()
    current = {(m.check_ref, m.control_id): m for m in session.scalars(select(Mapping))}
    for key, rationale in wanted.items():
        found = current.get(key)
        if found is None:
            session.add(
                Mapping(
                    check_ref=key[0],
                    control_id=key[1],
                    origin="derived",
                    status="approved",
                    rationale=rationale,
                )
            )
            report.added += 1
        elif found.origin == "derived" and found.decided_by is None:
            if found.status != "approved":
                found.status = "approved"
                report.restored += 1
            found.rationale = rationale
    for key, mapping in current.items():
        if (
            mapping.origin == "derived"
            and mapping.decided_by is None
            and mapping.status == "approved"
            and key not in wanted
        ):
            mapping.status = "rejected"
            mapping.rationale += " Its basis is gone, so it no longer counts."
            report.withdrawn += 1
    if report.changed:
        session.flush()
        entry = ledger.append(
            session,
            entry_type="mappings.derived",
            actor=actor,
            data_dir=data_dir,
            payload={
                "added": report.added,
                "restored": report.restored,
                "withdrawn": report.withdrawn,
                "derivedApproved": sum(
                    1
                    for m in session.scalars(
                        select(Mapping).where(
                            Mapping.origin == "derived", Mapping.status == "approved"
                        )
                    )
                ),
            },
        )
        report.ledger_seq = entry.seq
    session.commit()
    return report
