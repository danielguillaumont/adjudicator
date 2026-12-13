"""Framework catalogs and curated mappings, loaded from YAML. Pure: no database.

A catalog (``catalogs/*.yaml``) lists a framework's controls. Frameworks whose
text is licensed ship IDs and short neutral titles only (``text_included:
false``); the validator refuses anything that looks like copied text. Curated
mappings (``catalogs/mappings/*.yaml``) link tool checks to controls, each with
a one-line rationale.

See docs/frameworks.md for the format.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import yaml

CATALOG_SCHEMA: Final = "adjudicator.catalog/v1"
MAPPINGS_SCHEMA: Final = "adjudicator.mappings/v1"
MAX_FILE_BYTES: Final = 2 * 1024 * 1024
# Neutral titles for IDs-only frameworks stay short so they can't carry copied text.
MAX_NEUTRAL_TITLE: Final = 60
MAX_TITLE: Final = 600
MAX_RATIONALE: Final = 300

_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{1,58}$")
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,79}$")
_CHECK = re.compile(r"^(maester|scuba|prowler|tcm):[A-Za-z0-9][A-Za-z0-9.\-_]{0,110}$")
_URL = re.compile(r"^https://[^\s]+$")

_CATALOG_KEYS: Final = {
    "schema",
    "key",
    "name",
    "version",
    "licence",
    "source",
    "text_included",
    "auto_map_prefix",
    "families",
    "controls",
}
_REQUIRED_CATALOG_KEYS: Final = {
    "schema",
    "key",
    "name",
    "version",
    "licence",
    "source",
    "text_included",
    "controls",
}
_CONTROL_KEYS_TEXT: Final = {"ref", "family", "title", "text", "criticality"}
_CONTROL_KEYS_IDS_ONLY: Final = {"ref", "family", "title"}
_FAMILY_KEYS: Final = {"ref", "name", "text"}
_MAPPING_FILE_KEYS: Final = {"schema", "framework", "origin", "mappings"}
_MAPPING_KEYS: Final = {"check", "control", "rationale"}

CHECK_TOOLS: Final = {
    "maester": "maester",
    "scuba": "scubagear",
    "prowler": "prowler",
    "tcm": "tcm",
    "custom": "checks",
}


class CatalogError(ValueError):
    """A catalog or mapping file is invalid. The message names the file and the problem."""


@dataclass(frozen=True)
class CatalogControl:
    ref: str
    title: str
    family: str | None
    text: str | None


@dataclass(frozen=True)
class Catalog:
    key: str
    name: str
    version: str
    licence: str
    source: str
    text_included: bool
    auto_map_prefix: str | None
    controls: tuple[CatalogControl, ...]
    file_name: str
    sha256: str

    def control(self, ref: str) -> CatalogControl | None:
        return next((c for c in self.controls if c.ref == ref), None)


@dataclass(frozen=True)
class CuratedMapping:
    check_ref: str
    control_ref: str
    rationale: str


@dataclass(frozen=True)
class MappingFile:
    framework: str
    origin: str
    mappings: tuple[CuratedMapping, ...]
    file_name: str
    sha256: str


def check_tool(check_ref: str) -> str:
    """The importer tool name for a check ref (``scuba:…`` → ``scubagear``)."""
    prefix = check_ref.split(":", 1)[0]
    if prefix not in CHECK_TOOLS:
        raise CatalogError(f"Unknown check prefix in {check_ref!r}.")
    return CHECK_TOOLS[prefix]


# ------------------------------------------------------------------ reading


def _read_yaml(path: Path) -> tuple[Any, str]:
    raw = path.read_bytes()
    if len(raw) > MAX_FILE_BYTES:
        raise CatalogError(f"{path.name}: larger than {MAX_FILE_BYTES // 1024} KB.")
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise CatalogError(f"{path.name}: not valid UTF-8 YAML ({type(exc).__name__}).") from None
    return data, hashlib.sha256(raw).hexdigest()


def _text(where: str, data: Mapping[str, Any], key: str, *, limit: int = 300) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CatalogError(f"{where}: '{key}' is required and must be text.")
    if len(value) > limit:
        raise CatalogError(f"{where}: '{key}' is longer than {limit} characters.")
    return value.strip()


def _unknown(where: str, data: Mapping[str, Any], allowed: Iterable[str]) -> None:
    extra = sorted(set(data) - set(allowed))
    if extra:
        raise CatalogError(f"{where}: unexpected field(s) {', '.join(extra)}.")


# ------------------------------------------------------------------ catalogs


def licensed_text_problems(data: Any) -> list[str]:
    """For a ``text_included: false`` catalog, every string longer than a control's title.

    IDs-only catalogs may carry a reference, a family label and a short title;
    anything longer than the title (a description, a rationale, pasted text)
    is treated as possible licensed text.
    """
    if not isinstance(data, Mapping) or data.get("text_included") is not False:
        return []
    problems: list[str] = []
    for index, control in enumerate(data.get("controls") or []):
        if not isinstance(control, Mapping):
            continue
        title = control.get("title")
        title_len = len(title) if isinstance(title, str) else 0
        ref = control.get("ref", f"#{index + 1}")
        for key, value in control.items():
            if key in ("ref", "title", "family"):
                continue
            if isinstance(value, str) and len(value) > title_len:
                problems.append(f"control {ref}: '{key}' is longer than its title")
        if title_len > MAX_NEUTRAL_TITLE:
            problems.append(
                f"control {ref}: the title is longer than {MAX_NEUTRAL_TITLE} characters"
            )
    return problems


def validate_catalog(data: Any, *, file_name: str, sha256: str = "") -> Catalog:
    where = file_name
    if not isinstance(data, Mapping):
        raise CatalogError(f"{where}: the top level must be a mapping.")
    _unknown(where, data, _CATALOG_KEYS)
    missing = sorted(_REQUIRED_CATALOG_KEYS - set(data))
    if missing:
        raise CatalogError(f"{where}: missing required field(s) {', '.join(missing)}.")
    if data["schema"] != CATALOG_SCHEMA:
        raise CatalogError(f"{where}: schema must be {CATALOG_SCHEMA!r}.")
    key = _text(where, data, "key", limit=60)
    if not _KEY.match(key):
        raise CatalogError(f"{where}: key {key!r} must be lowercase letters, digits and dashes.")
    name = _text(where, data, "name", limit=200)
    version = _text(where, data, "version", limit=50)
    licence = _text(where, data, "licence", limit=200)
    source = _text(where, data, "source", limit=500)
    if not _URL.match(source):
        raise CatalogError(f"{where}: source must be an https URL.")
    text_included = data["text_included"]
    if not isinstance(text_included, bool):
        raise CatalogError(f"{where}: text_included must be true or false.")
    prefix = data.get("auto_map_prefix")
    if prefix is not None and (not isinstance(prefix, str) or not _CHECK.match(prefix + "X")):
        raise CatalogError(f"{where}: auto_map_prefix must start with 'maester:' or 'scuba:'.")
    if not text_included and data.get("families"):
        raise CatalogError(f"{where}: an IDs-only catalog can't include family text.")
    for family in data.get("families") or []:
        if not isinstance(family, Mapping):
            raise CatalogError(f"{where}: each family must be a mapping.")
        _unknown(f"{where} family", family, _FAMILY_KEYS)

    problems = licensed_text_problems(data)
    if problems:
        raise CatalogError(
            f"{where}: this catalog ships IDs only, but {problems[0]}. "
            "Keep titles short and neutral and leave the standard's text out."
        )

    controls_data = data["controls"]
    if not isinstance(controls_data, list) or not controls_data:
        raise CatalogError(f"{where}: controls must be a non-empty list.")
    allowed = _CONTROL_KEYS_TEXT if text_included else _CONTROL_KEYS_IDS_ONLY
    seen: set[str] = set()
    controls: list[CatalogControl] = []
    for index, item in enumerate(controls_data):
        here = f"{where} control #{index + 1}"
        if not isinstance(item, Mapping):
            raise CatalogError(f"{here}: must be a mapping.")
        _unknown(here, item, allowed)
        ref = _text(here, item, "ref", limit=80)
        here = f"{where} control {ref}"
        if not _REF.match(ref):
            raise CatalogError(f"{here}: the reference has unexpected characters.")
        if ref in seen:
            raise CatalogError(f"{here}: duplicate reference.")
        seen.add(ref)
        title = _text(here, item, "title", limit=MAX_TITLE if text_included else MAX_NEUTRAL_TITLE)
        family = _text(here, item, "family", limit=200) if item.get("family") else None
        text = _text(here, item, "text", limit=5000) if text_included else None
        controls.append(CatalogControl(ref=ref, title=title, family=family, text=text))

    return Catalog(
        key=key,
        name=name,
        version=version,
        licence=licence,
        source=source,
        text_included=text_included,
        auto_map_prefix=prefix,
        controls=tuple(controls),
        file_name=file_name,
        sha256=sha256,
    )


def load_catalog(path: Path) -> Catalog:
    data, digest = _read_yaml(path)
    return validate_catalog(data, file_name=path.name, sha256=digest)


def load_catalogs(directory: Path) -> list[Catalog]:
    catalogs = [load_catalog(path) for path in sorted(directory.glob("*.yaml"))]
    keys = [c.key for c in catalogs]
    duplicates = sorted({k for k in keys if keys.count(k) > 1})
    if duplicates:
        raise CatalogError(f"Two catalogs use the key {duplicates[0]!r}.")
    return catalogs


# ------------------------------------------------------------------ mappings


def validate_mapping_file(
    data: Any, *, file_name: str, catalogs: Mapping[str, Catalog], sha256: str = ""
) -> MappingFile:
    where = file_name
    if not isinstance(data, Mapping):
        raise CatalogError(f"{where}: the top level must be a mapping.")
    _unknown(where, data, _MAPPING_FILE_KEYS)
    if data.get("schema") != MAPPINGS_SCHEMA:
        raise CatalogError(f"{where}: schema must be {MAPPINGS_SCHEMA!r}.")
    framework = _text(where, data, "framework", limit=60)
    catalog = catalogs.get(framework)
    if catalog is None:
        raise CatalogError(f"{where}: no catalog has the key {framework!r}.")
    if data.get("origin") != "curated":
        raise CatalogError(f"{where}: origin must be 'curated'.")
    rows = data.get("mappings")
    if not isinstance(rows, list) or not rows:
        raise CatalogError(f"{where}: mappings must be a non-empty list.")
    seen: set[tuple[str, str]] = set()
    mappings: list[CuratedMapping] = []
    for index, row in enumerate(rows):
        here = f"{where} mapping #{index + 1}"
        if not isinstance(row, Mapping):
            raise CatalogError(f"{here}: must be a mapping.")
        _unknown(here, row, _MAPPING_KEYS)
        check_ref = _text(here, row, "check", limit=120)
        if not _CHECK.match(check_ref):
            raise CatalogError(
                f"{here}: check {check_ref!r} must look like 'maester:MT.1001' "
                "or 'prowler:<check_id>'."
            )
        control_ref = _text(here, row, "control", limit=80)
        if catalog.control(control_ref) is None:
            raise CatalogError(f"{here}: {framework} has no control {control_ref!r}.")
        rationale = _text(here, row, "rationale", limit=MAX_RATIONALE)
        pair = (check_ref, control_ref)
        if pair in seen:
            raise CatalogError(f"{here}: {check_ref} → {control_ref} is listed twice.")
        seen.add(pair)
        mappings.append(CuratedMapping(check_ref, control_ref, rationale))
    return MappingFile(
        framework=framework,
        origin="curated",
        mappings=tuple(mappings),
        file_name=file_name,
        sha256=sha256,
    )


def load_mapping_files(directory: Path, catalogs: Iterable[Catalog]) -> list[MappingFile]:
    by_key = {c.key: c for c in catalogs}
    files = []
    for path in sorted(directory.glob("*.yaml")):
        data, digest = _read_yaml(path)
        files.append(
            validate_mapping_file(data, file_name=path.name, catalogs=by_key, sha256=digest)
        )
    return files


def auto_mappings(catalog: Catalog) -> list[CuratedMapping]:
    """Checks that assess a control directly (ScubaGear policy → its own SCuBA control)."""
    if not catalog.auto_map_prefix:
        return []
    tool = check_tool(catalog.auto_map_prefix)
    label = {
        "scubagear": "ScubaGear",
        "maester": "Maester",
        "prowler": "Prowler",
        "tcm": "Microsoft TCM",
        "checks": "Custom checks",
    }[tool]
    return [
        CuratedMapping(
            check_ref=f"{catalog.auto_map_prefix}{control.ref}",
            control_ref=control.ref,
            rationale=f"{label} tests this {catalog.name} item directly.",
        )
        for control in catalog.controls
    ]


@dataclass(frozen=True)
class CatalogBundle:
    catalogs: tuple[Catalog, ...]
    mapping_files: tuple[MappingFile, ...]

    @property
    def fingerprint(self) -> str:
        """One hash over every catalog and mapping file, to tell whether anything changed."""
        parts = sorted(f"{c.file_name}:{c.sha256}" for c in self.catalogs)
        parts += sorted(f"mappings/{m.file_name}:{m.sha256}" for m in self.mapping_files)
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def load_bundle(directory: Path) -> CatalogBundle:
    if not directory.is_dir():
        raise CatalogError(f"The catalog folder {directory} doesn't exist.")
    catalogs = load_catalogs(directory)
    mapping_dir = directory / "mappings"
    mapping_files = load_mapping_files(mapping_dir, catalogs) if mapping_dir.is_dir() else []
    mapping_files += check_mapping_files(directory / "checks", catalogs)
    return CatalogBundle(tuple(catalogs), tuple(mapping_files))


def check_mapping_files(directory: Path, catalogs: Sequence[Catalog]) -> list[MappingFile]:
    """Built-in custom checks (v5 M0) declare their controls; they sync as curated mappings."""
    from adjudicator.checks import CheckProblem, load_checks

    if not directory.is_dir():
        return []
    try:
        checks = load_checks([directory])
    except CheckProblem as problem:
        raise CatalogError(f"checks/{problem}") from problem
    known = {c.key: c for c in catalogs}
    hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.glob("*.toml"))
    }
    grouped: dict[tuple[str, str], list[CuratedMapping]] = {}
    for check in checks:
        for framework, refs in check.controls.items():
            catalog = known.get(framework)
            if catalog is None:
                raise CatalogError(
                    f"checks/{check.origin}: {check.id} names unknown framework {framework!r}."
                )
            for ref in refs:
                if catalog.control(ref) is None:
                    raise CatalogError(
                        f"checks/{check.origin}: {check.id}: {framework} has no control {ref!r}."
                    )
                grouped.setdefault((check.origin, framework), []).append(
                    CuratedMapping(check.check_ref, ref, f"Custom check {check.id}: {check.title}")
                )
    return [
        MappingFile(
            framework=framework,
            origin="curated",
            mappings=tuple(rows),
            file_name=f"../checks/{origin}#{framework}",
            sha256=hashes[origin],
        )
        for (origin, framework), rows in sorted(grouped.items())
    ]
