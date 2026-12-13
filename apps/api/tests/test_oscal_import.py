"""OSCAL catalogs, profiles and crosswalks in (v3 M5): parsing, storage and derived
mappings that follow approvals and never override a person's decision."""

from __future__ import annotations

import json
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import oscal_import
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.dockets import framework_dockets, get_framework
from adjudicator.frameworks import add_owner_mapping, decide_mapping, sync_catalogs
from adjudicator.ledger import verify_database
from adjudicator.models import Control, CrosswalkPair, Framework, LedgerEntry, Mapping, Tenant
from adjudicator.oscal_import import OscalProblem
from adjudicator.oscal_store import derive_mappings, import_catalog, import_crosswalk

ROOT = Path(__file__).resolve().parents[3]
CONTENT = ROOT / "fixtures/oscal/content"
BUNDLE = load_bundle(get_settings().catalog_dir)
RESERVED = {c.key for c in BUNDLE.catalogs}
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _load(name: str, model: str) -> dict[str, Any]:
    return oscal_import.load((CONTENT / name).read_bytes(), model=model, file_name=name)


def _example(profile: bool = False, key: str = "example-controls") -> oscal_import.Catalog:
    return oscal_import.catalog_from_oscal(
        _load("example-catalog.json", "catalog"),
        key=key,
        file_name="example-catalog.json",
        sha256="0" * 64,
        profile=_load("example-profile.json", "profile") if profile else None,
    )


# ------------------------------------------------------------------ parsing


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return text.replace(chr(0x2014), "-").replace(chr(0x2019), "'").strip()


def test_nist_csf_oscal_matches_the_shipped_catalog() -> None:
    imported = oscal_import.catalog_from_oscal(
        _load("NIST_CSF_v2.0_catalog.json", "catalog"),
        key="csf-from-oscal",
        file_name="csf.json",
        sha256="0" * 64,
    )
    shipped = yaml.safe_load((ROOT / "catalogs/nist-csf-2.yaml").read_text(encoding="utf-8"))
    ours = {c["ref"]: c for c in shipped["controls"]}
    theirs = {c.ref: c for c in imported.controls}
    assert set(theirs) == set(ours) and len(ours) == 106
    for ref, control in ours.items():
        assert _plain(theirs[ref].text or "") == _plain(control["text"]), ref
    assert theirs["PR.AA-03"].family == (
        "PROTECT / Identity Management, Authentication, and Access Control (PR.AA)"
    )
    assert imported.version == "1.2.1"


def test_example_catalog_controls() -> None:
    catalog = _example()
    refs = [c.ref for c in catalog.controls]
    # Withdrawn EX-1(2) is skipped; the category CS.A is a family, not a control.
    assert refs == ["EX-1", "EX-1(1)", "EX-2", "EX-3", "CS.A-01"]
    ex1 = catalog.control("EX-1")
    assert ex1 is not None and ex1.family == "Example Family"
    assert ex1.text == (
        "a. Require [Assignment: authentication methods] for every user;\n"
        "b. Review sign-in methods yearly."
    )
    ex3 = catalog.control("EX-3")
    assert ex3 is not None and ex3.text == "Keep audit logs for [Assignment: 90 days; one year]."
    cs = catalog.control("CS.A-01")
    assert cs is not None and cs.family == "CATEGORISED / Category A (CS.A)"
    assert cs.title == "Outcome one is achieved"  # the title was just the ID
    assert catalog.name == "Example Controls (fictional)" and catalog.text_included


def test_profile_selects_with_children_and_exclusions() -> None:
    catalog = _example(profile=True)
    assert [c.ref for c in catalog.controls] == ["EX-1", "EX-1(1)"]
    assert catalog.name == "Example Baseline (fictional)"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"imports": []}, "no imports"),
        ({"imports": [{"href": "#x", "include-controls": [{"with-ids": ["ex-9"]}]}]}, "ex-9"),
        (
            {
                "imports": [
                    {"href": "#x", "include-controls": [{"matching": [{"pattern": "ex-*"}]}]}
                ]
            },
            "by pattern",
        ),
    ],
)
def test_profile_problems_are_specific(change: dict[str, Any], message: str) -> None:
    profile = {**_load("example-profile.json", "profile"), **change}
    with pytest.raises(OscalProblem, match=message):
        oscal_import.catalog_from_oscal(
            _load("example-catalog.json", "catalog"),
            key="example-controls",
            file_name="x",
            sha256="0" * 64,
            profile=profile,
        )


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"not json", "not OSCAL JSON"),
        (b'{"profile": {}}', "not an OSCAL catalog"),
        (b"[" * 200 + b"]" * 200, "not OSCAL JSON"),
        (b"\xff\xfe", "not OSCAL JSON"),
    ],
)
def test_bad_files_are_refused(data: bytes, message: str) -> None:
    with pytest.raises(OscalProblem, match=message):
        oscal_import.load(data, model="catalog", file_name="x.json")


def test_bad_keys_are_refused() -> None:
    with pytest.raises(OscalProblem, match="framework key"):
        _example(key="Bad Key!")


def test_crosswalk_pairs_translate_oscal_ids() -> None:
    crosswalk = oscal_import.crosswalk_from_oscal(
        _load("example-mapping.json", "mapping-collection"),
        source_framework="nist-csf-2",
        target_framework="example-controls",
        target_ids=oscal_import.oscal_ids(_load("example-catalog.json", "catalog")),
    )
    pairs = {(p.source, p.target, p.relationship) for p in crosswalk.pairs}
    assert ("PR.AA-03", "EX-1", "subset-of") in pairs
    assert ("PR.AA-03", "EX-1(1)", "subset-of") in pairs
    assert ("DE.CM-01", "EX-3", "no-relationship") in pairs
    assert crosswalk.name == "CSF 2.0 to Example Controls (fictional crosswalk)"


# ------------------------------------------------------------------ storage and derivation


@pytest.fixture
def db(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    return session


def _import_all(session: Session, data_dir: Path) -> Any:
    import_catalog(session, _example(), data_dir=data_dir, actor="tests", reserved=RESERVED)
    crosswalk = oscal_import.crosswalk_from_oscal(
        _load("example-mapping.json", "mapping-collection"),
        source_framework="nist-csf-2",
        target_framework="example-controls",
        target_ids=oscal_import.oscal_ids(_load("example-catalog.json", "catalog")),
    )
    return import_crosswalk(
        session,
        crosswalk,
        file_name="example-mapping.json",
        sha256="1" * 64,
        data_dir=data_dir,
        actor="tests",
    )


def _approved_on(session: Session, framework: str, ref: str, origin: str | None = None) -> set[str]:
    query = (
        select(Mapping.check_ref)
        .join(Control)
        .join(Framework)
        .where(Framework.key == framework, Control.ref == ref, Mapping.status == "approved")
    )
    if origin:
        query = query.where(Mapping.origin == origin)
    return set(session.scalars(query))


def test_crosswalk_derives_mappings_from_approved_ones(db: Session, data_dir: Path) -> None:
    report = _import_all(db, data_dir)
    assert report.unknown_sources == ["ZZ.ZZ-99"] and report.added == 4
    csf_aa03 = _approved_on(db, "nist-csf-2", "PR.AA-03")
    assert csf_aa03, "the shipped curated mappings cover PR.AA-03"
    assert _approved_on(db, "example-controls", "EX-1", "derived") == csf_aa03
    assert _approved_on(db, "example-controls", "EX-1(1)", "derived") == csf_aa03
    assert _approved_on(db, "example-controls", "EX-2") == _approved_on(
        db, "nist-csf-2", "PR.AA-01"
    )
    # no-relationship derives nothing.
    assert _approved_on(db, "example-controls", "EX-3") == set()
    derived = db.scalars(select(Mapping).where(Mapping.origin == "derived")).first()
    assert derived is not None and derived.rationale.startswith("Derived: ")
    assert "subset-of" in derived.rationale or "intersects-with" in derived.rationale
    assert report.derived is not None and report.derived.added == len(
        db.scalars(select(Mapping).where(Mapping.origin == "derived")).all()
    )
    # Importing again changes nothing.
    again = _import_all(db, data_dir)
    assert again.added == 0 and again.derived is not None and not again.derived.changed
    types = list(db.scalars(select(LedgerEntry.entry_type)))
    assert {"catalog.imported", "crosswalk.imported", "mappings.derived"} <= set(types)
    assert verify_database(db, data_dir).ok


def test_derived_mappings_follow_approvals_but_not_over_people(db: Session, data_dir: Path) -> None:
    _import_all(db, data_dir)
    basis = db.scalars(
        select(Mapping)
        .join(Control)
        .join(Framework)
        .where(
            Framework.key == "nist-csf-2", Control.ref == "PR.AA-03", Mapping.status == "approved"
        )
    ).first()
    assert basis is not None
    check = basis.check_ref
    # Reject the basis: the derived mappings for that check are withdrawn.
    decide_mapping(db, basis.id, decision="reject", actor="owner", data_dir=data_dir)
    assert check not in _approved_on(db, "example-controls", "EX-1")
    # Approve it again: they come back.
    decide_mapping(db, basis.id, decision="approve", actor="owner", data_dir=data_dir)
    assert check in _approved_on(db, "example-controls", "EX-1")
    # A person rejects one derived mapping: derivation never brings it back.
    derived = db.scalars(
        select(Mapping)
        .join(Control)
        .where(Control.ref == "EX-1", Mapping.check_ref == check, Mapping.origin == "derived")
    ).one()
    decide_mapping(db, derived.id, decision="reject", actor="owner", data_dir=data_dir)
    derive_mappings(db, data_dir=data_dir, actor="tests")
    db.refresh(derived)
    assert derived.status == "rejected" and derived.decided_by == "owner"


def test_an_owner_mapping_feeds_derivation(db: Session, data_dir: Path) -> None:
    _import_all(db, data_dir)
    check = db.scalars(select(Mapping.check_ref)).first()
    assert check is not None and check not in _approved_on(db, "example-controls", "EX-2")
    add_owner_mapping(
        db,
        check_ref=check,
        framework_key="nist-csf-2",
        control_ref="PR.AA-01",
        rationale="Owner says so (test).",
        actor="owner",
        data_dir=data_dir,
    ) if check not in _approved_on(db, "nist-csf-2", "PR.AA-01") else None
    assert check in _approved_on(db, "example-controls", "EX-2")


def test_derived_mappings_count_for_statuses(db: Session, data_dir: Path) -> None:
    from adjudicator import demo

    demo.seed(db, data_dir, demo.FIXTURE_DIR)
    _import_all(db, data_dir)
    tenant = db.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()
    dockets = {
        d.control.ref: d
        for d in framework_dockets(db, tenant, get_framework(db, "example-controls"), NOW)
    }
    csf = {
        d.control.ref: d
        for d in framework_dockets(db, tenant, get_framework(db, "nist-csf-2"), NOW)
    }
    assert set(dockets["EX-1"].checks) == set(csf["PR.AA-03"].checks)
    assert dockets["EX-1"].status.status == csf["PR.AA-03"].status.status
    assert dockets["EX-3"].status.status == "no_evidence"


def test_shipped_keys_cannot_be_replaced(db: Session, data_dir: Path) -> None:
    with pytest.raises(OscalProblem, match="ships with Adjudicator"):
        import_catalog(
            db, _example(key="nist-csf-2"), data_dir=data_dir, actor="tests", reserved=RESERVED
        )


def test_a_crosswalk_for_unknown_frameworks_is_refused(db: Session, data_dir: Path) -> None:
    crosswalk = oscal_import.crosswalk_from_oscal(
        _load("example-mapping.json", "mapping-collection"),
        source_framework="nist-csf-2",
        target_framework="nope",
    )
    with pytest.raises(OscalProblem, match="No framework 'nope'"):
        import_crosswalk(
            db, crosswalk, file_name="m.json", sha256="1" * 64, data_dir=data_dir, actor="tests"
        )
    assert db.scalar(select(CrosswalkPair.id)) is None


def test_cli_import_round_trip(
    db: Session, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main as cli_main

    assert (
        cli_main(
            [
                "catalog",
                "import-oscal",
                str(CONTENT / "example-catalog.json"),
                "--key",
                "example-controls",
                "--profile",
                str(CONTENT / "example-profile.json"),
            ]
        )
        == 0
    )
    assert "Imported example-controls" in capsys.readouterr().out
    assert (
        cli_main(
            [
                "catalog",
                "import-crosswalk",
                str(CONTENT / "example-mapping.json"),
                "--source",
                "nist-csf-2",
                "--target",
                "example-controls",
                "--target-catalog",
                str(CONTENT / "example-catalog.json"),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Skipped 1 unknown source controls: ZZ.ZZ-99." in out
    # The baseline has only EX-1 and EX-1(1): the EX-2 and EX-3 pairs are skipped.
    assert "Skipped 2 unknown target controls" in out
    assert cli_main(["catalog", "derive"]) == 0
    assert "Nothing changed." in capsys.readouterr().out
    assert cli_main(["catalog", "import-oscal", "missing.json", "--key", "x-y-z"]) == 1
    assert json.loads(json.dumps({"ok": True}))
