"""Catalog files: schema, licensing rules, curated mapping coverage. No database."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from adjudicator.catalogs import (
    MAX_NEUTRAL_TITLE,
    CatalogError,
    auto_mappings,
    licensed_text_problems,
    load_bundle,
    validate_catalog,
    validate_mapping_file,
)
from adjudicator.config import ROOT_DIR
from adjudicator.parsers import parse_for_tool

CATALOG_DIR = ROOT_DIR / "catalogs"
FIXTURES = ROOT_DIR / "fixtures" / "harbourline"
FULL_TEXT_ALLOWED = {"nist-csf-2", "cisa-scuba"}


def _raw(name: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((CATALOG_DIR / name).read_text(encoding="utf-8"))
    return data


def _fixture_check_refs() -> set[str]:
    refs: set[str] = set()
    for tool, pattern in (("maester", "maester/*.json"), ("scubagear", "scubagear/*/*.json")):
        for path in sorted(FIXTURES.glob(pattern)):
            refs.update(r.check_ref for r in parse_for_tool(tool, path.read_bytes()).results)
    return refs


def test_every_shipped_catalog_and_mapping_file_validates() -> None:
    bundle = load_bundle(CATALOG_DIR)
    counts = {c.key: len(c.controls) for c in bundle.catalogs}
    assert counts == {
        "cis-m365": 144,
        "cisa-scuba": 109,
        "iso-27001-2022": 93,
        "nist-csf-2": 106,
        "soc2-tsc-2017": 61,
    }
    assert {m.file_name for m in bundle.mapping_files} == {
        "maester-nist-csf-2.yaml",
        "prowler-cis-m365.yaml",
        "scubagear-nist-csf-2.yaml",
        "tcm-nist-csf-2.yaml",
        # Built-in custom checks (v5 M0) declare their controls; one entry per framework.
        "../checks/entra.toml#iso-27001-2022",
        "../checks/entra.toml#nist-csf-2",
        "../checks/entra.toml#soc2-tsc-2017",
    }


def test_only_public_domain_and_cc0_frameworks_ship_text() -> None:
    for catalog in load_bundle(CATALOG_DIR).catalogs:
        if catalog.text_included:
            assert catalog.key in FULL_TEXT_ALLOWED, catalog.key
            assert "Public domain" in catalog.licence or "CC0" in catalog.licence
        else:
            assert all(c.text is None for c in catalog.controls)
            assert "text not included" in catalog.licence


@pytest.mark.parametrize("path", sorted(CATALOG_DIR.glob("*.yaml")), ids=lambda p: p.name)
def test_ids_only_catalogs_have_no_text_longer_than_the_title(path: Path) -> None:
    """The licensing AC: a text_included: false catalog never carries text."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert licensed_text_problems(data) == []
    if data["text_included"] is False:
        for control in data["controls"]:
            assert set(control) <= {"ref", "family", "title"}, control["ref"]
            assert len(control["title"]) <= MAX_NEUTRAL_TITLE


def test_the_licensing_check_catches_pasted_text() -> None:
    data = copy.deepcopy(_raw("iso-27001-2022.yaml"))
    data["controls"][0]["description"] = "A long paragraph pasted from the standard. " * 3
    assert licensed_text_problems(data) == ["control 5.1: 'description' is longer than its title"]
    with pytest.raises(CatalogError, match="ships IDs only"):
        validate_catalog(data, file_name="iso-27001-2022.yaml")

    data = copy.deepcopy(_raw("cis-m365.yaml"))
    data["controls"][0]["text"] = "Full recommendation text copied from the benchmark."
    with pytest.raises(CatalogError, match="ships IDs only"):
        validate_catalog(data, file_name="cis-m365.yaml")

    data = copy.deepcopy(_raw("soc2-tsc-2017.yaml"))
    data["controls"][0]["title"] = "x" * (MAX_NEUTRAL_TITLE + 1)
    with pytest.raises(CatalogError, match="longer than 60"):
        validate_catalog(data, file_name="soc2-tsc-2017.yaml")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.pop("licence"), "missing required field"),
        (lambda d: d.update(licence="  "), "'licence' is required"),
        (lambda d: d.update(schema="other/v9"), "schema must be"),
        (lambda d: d.update(key="Not A Key"), "lowercase letters"),
        (lambda d: d.update(source="http://insecure.example"), "https URL"),
        (lambda d: d.update(text_included="yes"), "true or false"),
        (lambda d: d.update(surprise=1), "unexpected field"),
        (lambda d: d.update(controls=[]), "non-empty list"),
        (lambda d: d["controls"].append(dict(d["controls"][0])), "duplicate reference"),
        (lambda d: d["controls"][0].pop("text"), "'text' is required"),
        (lambda d: d["controls"][0].update(ref="bad ref!"), "unexpected characters"),
        (lambda d: d.update(auto_map_prefix="graph:"), "auto_map_prefix"),
    ],
)
def test_catalog_schema_rejects_bad_files(change: Any, message: str) -> None:
    data = copy.deepcopy(_raw("nist-csf-2.yaml"))
    change(data)
    with pytest.raises(CatalogError, match=message):
        validate_catalog(data, file_name="nist-csf-2.yaml")


def test_mapping_files_are_validated_against_their_catalog() -> None:
    catalogs = {c.key: c for c in load_bundle(CATALOG_DIR).catalogs}
    good = {
        "schema": "adjudicator.mappings/v1",
        "framework": "nist-csf-2",
        "origin": "curated",
        "mappings": [{"check": "maester:MT.1001", "control": "PR.AA-03", "rationale": "Why."}],
    }
    assert len(validate_mapping_file(good, file_name="m.yaml", catalogs=catalogs).mappings) == 1
    cases: list[tuple[dict[str, Any], str]] = [
        ({**good, "framework": "nope"}, "no catalog"),
        ({**good, "origin": "ai_suggested"}, "origin must be 'curated'"),
        ({**good, "mappings": [{**good["mappings"][0], "control": "PR.ZZ-99"}]}, "no control"),
        ({**good, "mappings": [{**good["mappings"][0], "check": "MT.1001"}]}, "must look like"),
        ({**good, "mappings": [{**good["mappings"][0], "rationale": ""}]}, "rationale"),
        ({**good, "mappings": [good["mappings"][0], good["mappings"][0]]}, "listed twice"),
    ]
    for data, message in cases:
        with pytest.raises(CatalogError, match=message):
            validate_mapping_file(data, file_name="m.yaml", catalogs=catalogs)


def test_every_fixture_check_has_a_curated_nist_mapping() -> None:
    bundle = load_bundle(CATALOG_DIR)
    curated = {
        m.check_ref for f in bundle.mapping_files if f.framework == "nist-csf-2" for m in f.mappings
    }
    refs = _fixture_check_refs()
    assert len(refs) == 134
    assert refs - curated == set()


def test_every_scubagear_fixture_check_maps_to_its_own_scuba_control() -> None:
    scuba = next(c for c in load_bundle(CATALOG_DIR).catalogs if c.key == "cisa-scuba")
    auto = {m.check_ref: m.control_ref for m in auto_mappings(scuba)}
    for ref in (r for r in _fixture_check_refs() if r.startswith("scuba:")):
        assert auto[ref] == ref.removeprefix("scuba:")


def test_cis_auto_mappings_target_maester_cis_tests() -> None:
    cis = next(c for c in load_bundle(CATALOG_DIR).catalogs if c.key == "cis-m365")
    rows = auto_mappings(cis)
    assert rows[0].check_ref == "maester:CIS.M365.1.1.1" and rows[0].control_ref == "1.1.1"
    assert len(rows) == 144


def test_nist_catalog_has_every_function_and_the_core_subcategories() -> None:
    nist = next(c for c in load_bundle(CATALOG_DIR).catalogs if c.key == "nist-csf-2")
    functions = {c.ref.split(".")[0] for c in nist.controls}
    assert functions == {"GV", "ID", "PR", "DE", "RS", "RC"}
    mfa = nist.control("PR.AA-03")
    assert mfa is not None and mfa.text == "Users, services, and hardware are authenticated"


def _load_script(name: str) -> ModuleType:
    path = ROOT_DIR / "scripts" / "catalogs" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"catalog_script_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_generated_catalogs_match_their_generators(tmp_path: Path) -> None:
    scuba = _load_script("build_scuba_catalog")
    assert scuba.build() == (CATALOG_DIR / "cisa-scuba.yaml").read_text(encoding="utf-8")

    ids_only = _load_script("write_id_only_catalogs")
    ids_only.OUT = tmp_path
    assert ids_only.main() == 0
    for name in ("cis-m365.yaml", "iso-27001-2022.yaml", "soc2-tsc-2017.yaml"):
        assert (tmp_path / name).read_text(encoding="utf-8") == (CATALOG_DIR / name).read_text(
            encoding="utf-8"
        ), name


def test_nist_extractor_parses_the_publication_layout(tmp_path: Path) -> None:
    """A miniature of the pdftotext layout, so the parser is tested without the PDF."""
    extractor = _load_script("extract_nist_csf")
    sample = "\n".join(
        [
            "GOVERN (GV): The organization's strategy is established",
            "   • Organizational Context (GV.OC): The circumstances are understood",
            "        o GV.OC-01: The organizational mission is understood and informs",
            "          cybersecurity risk management",
            "NIST CSWP 29",
            "February 26, 2024",
            "12",
            "        o GV.OC-02: Stakeholders are understood -- including suppliers",
            "Appendix B. Something else",
        ]
    )
    functions, controls = extractor.parse(sample)
    assert functions == [
        {"ref": "GV", "name": "Govern (GV)", "text": "The organization's strategy is established"}
    ]
    assert [c["ref"] for c in controls] == ["GV.OC-01", "GV.OC-02"]
    assert controls[0]["text"] == (
        "The organizational mission is understood and informs cybersecurity risk management"
    )
    assert controls[0]["family"] == "Govern (GV) / Organizational Context (GV.OC)"
    assert controls[1]["text"] == "Stakeholders are understood — including suppliers"


def test_prowler_cis_mappings_only_use_ids() -> None:
    """Derived from Prowler's metadata: IDs only, every row to a shipped CIS control."""
    bundle = load_bundle(CATALOG_DIR)
    prowler_file = next(m for m in bundle.mapping_files if m.file_name == "prowler-cis-m365.yaml")
    assert prowler_file.framework == "cis-m365"
    assert len(prowler_file.mappings) >= 100
    for row in prowler_file.mappings:
        assert row.check_ref.startswith("prowler:")
        assert row.rationale.startswith("Prowler maps this check to CIS M365")
