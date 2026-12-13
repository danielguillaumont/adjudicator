"""OSCAL catalogs, profiles and mappings in (v3 M5, ADR 0027). Pure: bytes in, values out.

``catalog_from_oscal`` turns an OSCAL catalog (optionally narrowed by a profile, such
as an SP 800-53 baseline) into the same ``Catalog`` the YAML catalogs load into, so an
imported framework behaves like a shipped one. ``crosswalk_from_oscal`` reads an OSCAL
mapping collection into (source ref, target ref, relationship) pairs.

What's kept from a catalog: each control's reference (its unclassed ``label`` prop,
e.g. ``AC-2(1)``), title, family (group title, plus the parent's title for CSF-style
categories) and statement text with parameters shown as ``[Assignment: ...]``.
Withdrawn controls are skipped. Controls of class ``category`` (CSF 2.0's categories)
become part of the family, not controls. Profiles: ``include-all``,
``include-controls``/``exclude-controls`` with ``with-ids`` and ``with-child-controls``.
``merge`` and ``modify`` are not applied (Adjudicator doesn't change control text).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Final

from adjudicator.catalogs import Catalog, CatalogControl
from adjudicator.parsers.common import MAX_UPLOAD_BYTES, check_json_depth

_PARAM: Final = re.compile(r"\{\{\s*insert:\s*param,\s*([^\s}]+)\s*\}\}")
_KEY: Final = re.compile(r"^[a-z0-9][a-z0-9-]{1,58}[a-z0-9]$")
# NIST IR 8477 set-theory relationships under which a source control's evidence speaks
# (at least in part) for the target. Others, such as no-relationship, are kept but
# derive nothing.
DERIVING: Final = frozenset(
    {"equivalent-to", "equal-to", "subset-of", "superset-of", "intersects-with"}
)
_RELATION: Final = re.compile(r"^[A-Za-z_][\w.\-]{0,60}$")


class OscalProblem(ValueError):
    """The file isn't an OSCAL document we can use. The message says why."""


def load(data: bytes, *, model: str, file_name: str) -> dict[str, Any]:
    """Parse an OSCAL JSON document of ``model`` ("catalog", "profile", "mapping-collection")."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise OscalProblem(f"{file_name}: larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    try:
        text = data.decode("utf-8-sig")
        check_json_depth(text)
        doc = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise OscalProblem(f"{file_name}: not OSCAL JSON ({error}).") from None
    if not isinstance(doc, dict) or not isinstance(doc.get(model), dict):
        found = ", ".join(sorted(doc)) if isinstance(doc, dict) else type(doc).__name__
        raise OscalProblem(f"{file_name}: not an OSCAL {model} (top level has {found}).")
    body: dict[str, Any] = doc[model]
    return body


def _props(node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    props = node.get("props")
    return [p for p in props if isinstance(p, Mapping)] if isinstance(props, list) else []


def _label(node: Mapping[str, Any]) -> str | None:
    for prop in _props(node):
        value = prop.get("value")
        if prop.get("name") == "label" and "class" not in prop and isinstance(value, str):
            return value.strip()
    return None


def _withdrawn(node: Mapping[str, Any]) -> bool:
    return any(
        p.get("name") == "status" and str(p.get("value")).lower() in ("withdrawn", "moved")
        for p in _props(node)
    )


def _params(node: Mapping[str, Any], inherited: dict[str, str]) -> dict[str, str]:
    found = dict(inherited)
    for param in node.get("params") or []:
        if isinstance(param, Mapping) and isinstance(param.get("id"), str):
            label = param.get("label")
            if not isinstance(label, str) or not label.strip():
                select = param.get("select")
                choices = select.get("choice") if isinstance(select, Mapping) else None
                label = "; ".join(map(str, choices)) if isinstance(choices, list) else param["id"]
            found[param["id"]] = label.strip()
    return found


def _prose(text: str, params: Mapping[str, str]) -> str:
    return _PARAM.sub(lambda m: f"[Assignment: {params.get(m.group(1), m.group(1))}]", text).strip()


def _statement(node: Mapping[str, Any], params: Mapping[str, str]) -> str:
    lines: list[str] = []

    def walk(parts: Iterable[Any], depth: int) -> None:
        for part in parts:
            if not isinstance(part, Mapping) or depth > 8:
                continue
            prose = part.get("prose")
            if isinstance(prose, str) and prose.strip():
                label = _label(part)
                text = _prose(prose, params)
                lines.append(("  " * depth) + (f"{label} {text}" if label else text))
            walk(part.get("parts") or [], depth + (1 if prose else 0))

    statements = [
        p
        for p in node.get("parts") or []
        if isinstance(p, Mapping) and p.get("name") == "statement"
    ]
    walk(statements, 0)
    return "\n".join(lines)


@dataclass(frozen=True)
class _Found:
    oscal_id: str
    control: CatalogControl
    parent: str | None


def _controls(catalog: Mapping[str, Any]) -> Iterator[_Found]:
    def visit(
        node: Mapping[str, Any], family: str | None, parent: str | None, params: dict[str, str]
    ) -> Iterator[_Found]:
        oscal_id = node.get("id")
        if not isinstance(oscal_id, str) or _withdrawn(node):
            return
        mine = _params(node, params)
        label = _label(node) or oscal_id.upper()
        title = str(node.get("title") or "").strip()
        text = _statement(node, mine)
        if node.get("class") == "category":
            # CSF-style: a category groups subcategories; it isn't assessed itself.
            name = label if label and label != oscal_id else title
            sub_family = f"{family} / {name}" if family else name
            for child in node.get("controls") or []:
                if isinstance(child, Mapping):
                    yield from visit(child, sub_family, None, mine)
            return
        if not title or title in (label, oscal_id):
            title = text.splitlines()[0] if text else label
        yield _Found(
            oscal_id,
            CatalogControl(ref=label[:80], title=title[:300], family=family, text=text or None),
            parent,
        )
        for child in node.get("controls") or []:
            if isinstance(child, Mapping):
                yield from visit(child, family, oscal_id, mine)

    def groups(nodes: Iterable[Any], family: str | None) -> Iterator[_Found]:
        for group in nodes:
            if not isinstance(group, Mapping):
                continue
            title = str(group.get("title") or group.get("id") or "").strip()
            name = f"{family} / {title}" if family else title
            for control in group.get("controls") or []:
                if isinstance(control, Mapping):
                    yield from visit(control, name, None, _params(group, {}))
            yield from groups(group.get("groups") or [], name)

    yield from groups(catalog.get("groups") or [], None)
    for control in catalog.get("controls") or []:
        if isinstance(control, Mapping):
            yield from visit(control, None, None, {})


def _selected(profile: Mapping[str, Any], found: list[_Found]) -> set[str]:
    imports = profile.get("imports")
    if not isinstance(imports, list) or not imports:
        raise OscalProblem("The profile has no imports, so it selects no controls.")
    children: dict[str, list[str]] = {}
    for item in found:
        if item.parent:
            children.setdefault(item.parent, []).append(item.oscal_id)
    every = {item.oscal_id for item in found}

    def ids(selectors: Any) -> set[str]:
        chosen: set[str] = set()
        for selector in selectors if isinstance(selectors, list) else []:
            if not isinstance(selector, Mapping):
                continue
            wanted = [i for i in selector.get("with-ids") or [] if isinstance(i, str)]
            if selector.get("matching"):
                raise OscalProblem("Profiles that select controls by pattern aren't supported.")
            stack = list(wanted)
            while stack:
                current = stack.pop()
                chosen.add(current)
                if selector.get("with-child-controls") == "yes":
                    stack.extend(children.get(current, []))
        return chosen

    selected: set[str] = set()
    for item in imports:
        if not isinstance(item, Mapping):
            continue
        included = every if "include-all" in item else ids(item.get("include-controls"))
        selected |= included - ids(item.get("exclude-controls"))
    missing = sorted(selected - every)
    if missing:
        shown = ", ".join(missing[:5])
        raise OscalProblem(
            f"The profile selects {len(missing)} controls the catalog doesn't have "
            f"(withdrawn, or another catalog): {shown}."
        )
    return selected


def catalog_from_oscal(
    catalog: Mapping[str, Any],
    *,
    key: str,
    file_name: str,
    sha256: str,
    profile: Mapping[str, Any] | None = None,
    name: str | None = None,
    licence: str = "Imported from OSCAL by the owner",
    source: str = "",
) -> Catalog:
    """An Adjudicator catalog from an OSCAL catalog, narrowed by ``profile`` if given."""
    if not _KEY.match(key):
        raise OscalProblem(
            "The framework key must be 3 to 60 characters: lower-case letters, digits and "
            "hyphens (e.g. nist-800-53-r5-moderate)."
        )
    found = list(_controls(catalog))
    if profile is not None:
        keep = _selected(profile, found)
        found = [item for item in found if item.oscal_id in keep]
    if not found:
        raise OscalProblem("The catalog has no controls to import.")
    refs = [item.control.ref for item in found]
    duplicates = sorted({r for r in refs if refs.count(r) > 1})
    if duplicates:
        raise OscalProblem(f"Two controls share a reference: {', '.join(duplicates[:5])}.")
    metadata = _metadata(catalog)
    title = _metadata(profile).get("title") if profile is not None else None
    return Catalog(
        key=key,
        name=str(name or title or metadata.get("title") or key)[:200],
        version=str(metadata.get("version") or "unversioned")[:50],
        licence=licence[:200],
        source=source[:500],
        text_included=True,
        auto_map_prefix=None,
        controls=tuple(item.control for item in found),
        file_name=file_name,
        sha256=sha256,
    )


def _metadata(document: Mapping[str, Any]) -> Mapping[str, Any]:
    metadata = document.get("metadata")
    return metadata if isinstance(metadata, Mapping) else {}


def oscal_ids(catalog: Mapping[str, Any]) -> dict[str, str]:
    """OSCAL control id -> Adjudicator ref, for reading mappings that use OSCAL ids."""
    return {item.oscal_id: item.control.ref for item in _controls(catalog)}


@dataclass(frozen=True)
class CrosswalkPair:
    source: str
    target: str
    relationship: str


@dataclass(frozen=True)
class Crosswalk:
    name: str
    source_framework: str
    target_framework: str
    pairs: tuple[CrosswalkPair, ...]


def crosswalk_from_oscal(
    collection: Mapping[str, Any],
    *,
    source_framework: str,
    target_framework: str,
    source_ids: Mapping[str, str] | None = None,
    target_ids: Mapping[str, str] | None = None,
) -> Crosswalk:
    """Pairs from an OSCAL mapping collection. Control ids are translated through
    ``source_ids``/``target_ids`` (OSCAL id -> ref) when given, else used as refs."""
    pairs: set[CrosswalkPair] = set()
    mappings = collection.get("mappings")
    if isinstance(mappings, Mapping):
        mappings = [mappings]
    if not isinstance(mappings, list) or not mappings:
        raise OscalProblem("The mapping collection has no mappings.")
    for mapping in mappings:
        for item in (mapping.get("maps") or []) if isinstance(mapping, Mapping) else []:
            if not isinstance(item, Mapping):
                continue
            relationship = item.get("relationship")
            if not isinstance(relationship, str) or not _RELATION.match(relationship):
                raise OscalProblem(
                    f"A mapping entry has no usable relationship ({relationship!r})."
                )
            sources = _ids(item.get("sources"), source_ids)
            targets = _ids(item.get("targets"), target_ids)
            for source in sources:
                for target in targets:
                    pairs.add(CrosswalkPair(source, target, str(relationship)))
    if not pairs:
        raise OscalProblem("The mapping collection maps no controls.")
    metadata = _metadata(collection)
    return Crosswalk(
        name=str(metadata.get("title") or "OSCAL mapping")[:200],
        source_framework=source_framework,
        target_framework=target_framework,
        pairs=tuple(sorted(pairs, key=lambda p: (p.source, p.target, p.relationship))),
    )


def _ids(items: Any, translate: Mapping[str, str] | None) -> list[str]:
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, Mapping) or item.get("type") != "control":
            continue
        ref = item.get("id-ref")
        if isinstance(ref, str) and ref:
            out.append(translate.get(ref, ref) if translate else ref)
    return out


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
