"""Separation-of-duties rules as data (v4 M3).

Pure: no database, no FastAPI. A rule names two or more *sides*; a principal
matches when it holds at least one item of every side, directly or through
(nested) group membership. Items are directory roles at directory scope (by
name, active or PIM-eligible), groups (by display name) and Microsoft Graph
application permissions (by value).

Rules live in TOML files (``catalogs/sod/`` ships the built-in ones, and a
tenant adds its own under ``<data dir>/sod/``). Each rule carries an ``expect``
block of fictional holders that must and must not match, checked by
``adj sod test``.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

RULE_ID = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)+$")
KINDS: Final[tuple[str, ...]] = ("roles", "groups", "permissions")
KIND_LABEL: Final[dict[str, str]] = {
    "roles": "role",
    "groups": "group",
    "permissions": "permission",
}
MAX_RULE_FILE_BYTES: Final = 256 * 1024


class RuleProblem(ValueError):
    """A rule file that can't be used, with the file and the reason."""


@dataclass(frozen=True)
class Side:
    name: str
    roles: frozenset[str] = frozenset()
    groups: frozenset[str] = frozenset()
    permissions: frozenset[str] = frozenset()

    def items(self) -> Iterable[tuple[str, str]]:
        for kind in KINDS:
            for value in sorted(getattr(self, kind)):
                yield kind, value


@dataclass(frozen=True)
class Expect:
    fixture: str
    match: tuple[str, ...] = ()
    no_match: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    why: str
    sides: tuple[Side, ...]
    sources: tuple[dict[str, str], ...] = ()
    frameworks: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    expect: Expect | None = None
    origin: str = ""


@dataclass(frozen=True)
class HeldSide:
    name: str
    via: tuple[str, ...]  # plain-English: "Privileged Role Administrator (eligible)"
    # Every role, group or permission name on the way, so a review can flag the grant
    # that carries this side (for example the outer group of a nested chain).
    through: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Match:
    rule: Rule
    key: str
    label: str
    kind: str
    sides: tuple[HeldSide, ...]

    def sentence(self) -> str:
        held = "; ".join(f"{s.name}: {', '.join(s.via)}" for s in self.sides)
        return f"{self.label} matches {self.rule.id} ({self.rule.title}). {held}."


# ------------------------------------------------------------------ loading


def _strings(value: object, where: str) -> frozenset[str]:
    if value is None:
        return frozenset()
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise RuleProblem(f"{where} must be a list of names.")
    return frozenset(v.strip() for v in value)


def parse_rules(data: Mapping[str, Any], origin: str) -> list[Rule]:
    raw = data.get("rule")
    if not isinstance(raw, list) or not raw:
        raise RuleProblem(f"{origin}: no [[rule]] tables.")
    rules: list[Rule] = []
    for index, item in enumerate(raw, start=1):
        where = f"{origin}, rule {index}"
        if not isinstance(item, dict):
            raise RuleProblem(f"{where}: not a table.")
        rule_id = str(item.get("id") or "")
        if not RULE_ID.match(rule_id):
            raise RuleProblem(f"{where}: id {rule_id!r} should look like SOD-ENTRA-01.")
        where = f"{origin}, {rule_id}"
        title = str(item.get("title") or "").strip()
        why = " ".join(str(item.get("why") or "").split())
        if not title or not why:
            raise RuleProblem(f"{where}: give a title and a why.")
        sides_raw = item.get("side")
        if not isinstance(sides_raw, list) or len(sides_raw) < 2:
            raise RuleProblem(f"{where}: a rule needs at least two [[rule.side]] tables.")
        sides: list[Side] = []
        for number, side in enumerate(sides_raw, start=1):
            if not isinstance(side, dict) or not str(side.get("name") or "").strip():
                raise RuleProblem(f"{where}: side {number} needs a name.")
            built = Side(
                name=str(side["name"]).strip(),
                roles=_strings(side.get("roles"), f"{where}: side {number} roles"),
                groups=_strings(side.get("groups"), f"{where}: side {number} groups"),
                permissions=_strings(
                    side.get("permissions"), f"{where}: side {number} permissions"
                ),
            )
            if not any(True for _ in built.items()):
                raise RuleProblem(
                    f"{where}: side {built.name!r} names no role, group or permission."
                )
            sides.append(built)
        sources = item.get("source") or []
        if not isinstance(sources, list) or not sources:
            raise RuleProblem(f"{where}: cite at least one [[rule.source]] for why it's toxic.")
        clean_sources: list[dict[str, str]] = []
        for source in sources:
            if not isinstance(source, dict) or not source.get("title") or not source.get("url"):
                raise RuleProblem(f"{where}: each source needs a title and a url.")
            url = str(source["url"])
            if not url.startswith("https://"):
                raise RuleProblem(f"{where}: source URLs must be https.")
            clean_sources.append({"title": str(source["title"]), "url": url})
        frameworks_raw = item.get("frameworks") or {}
        if not isinstance(frameworks_raw, dict):
            raise RuleProblem(f"{where}: frameworks must be a table of framework = [control IDs].")
        frameworks = {
            str(k): tuple(sorted(_strings(v, f"{where}: frameworks.{k}")))
            for k, v in frameworks_raw.items()
        }
        expect = None
        expect_raw = item.get("expect")
        if expect_raw is not None:
            if not isinstance(expect_raw, dict) or not expect_raw.get("fixture"):
                raise RuleProblem(f"{where}: expect needs a fixture.")
            expect = Expect(
                fixture=str(expect_raw["fixture"]),
                match=tuple(sorted(_strings(expect_raw.get("match"), f"{where}: expect.match"))),
                no_match=tuple(
                    sorted(_strings(expect_raw.get("no_match"), f"{where}: expect.no_match"))
                ),
            )
            if not expect.match and not expect.no_match:
                raise RuleProblem(f"{where}: expect names nobody.")
        rules.append(
            Rule(
                id=rule_id,
                title=title,
                why=why,
                sides=tuple(sides),
                sources=tuple(clean_sources),
                frameworks=frameworks,
                expect=expect,
                origin=origin,
            )
        )
    return rules


def load_rules(directories: Sequence[Path]) -> list[Rule]:
    """Every ``*.toml`` rule in ``directories`` (missing ones are skipped). IDs are unique."""
    rules: list[Rule] = []
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.toml")):
            if path.stat().st_size > MAX_RULE_FILE_BYTES:
                raise RuleProblem(f"{path.name}: larger than {MAX_RULE_FILE_BYTES // 1024} KB.")
            try:
                data = tomllib.loads(path.read_text(encoding="utf-8"))
            except tomllib.TOMLDecodeError as error:
                raise RuleProblem(f"{path.name}: not valid TOML ({error}).") from error
            rules.extend(parse_rules(data, path.name))
    seen: dict[str, str] = {}
    for rule in rules:
        if rule.id in seen:
            raise RuleProblem(f"{rule.id} is defined in both {seen[rule.id]} and {rule.origin}.")
        seen[rule.id] = rule.origin
    return sorted(rules, key=lambda r: r.id)


# ---------------------------------------------------------------- matching


@dataclass
class Holdings:
    """What a snapshot says each principal holds. Names compare case-insensitively."""

    labels: dict[str, tuple[str, str]] = field(default_factory=dict)  # key -> (label, kind)
    group_names: dict[str, str] = field(default_factory=dict)  # group key -> display name
    roles: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # key -> (name, how)
    permissions: dict[str, set[str]] = field(default_factory=dict)
    member_of: dict[str, set[str]] = field(default_factory=dict)  # key -> direct group keys

    def _groups(self, key: str) -> dict[str, list[str]]:
        """Transitive groups of ``key``: group key -> chain of group names to it."""
        found: dict[str, list[str]] = {}
        queue: list[tuple[str, list[str]]] = [(g, []) for g in sorted(self.member_of.get(key, ()))]
        while queue:
            group, chain = queue.pop(0)
            if group in found:
                continue
            name = self.group_names.get(group, group)
            found[group] = [*chain, name]
            queue.extend((g, found[group]) for g in sorted(self.member_of.get(group, ())))
        return found

    def effective(self, key: str) -> dict[tuple[str, str], tuple[str, frozenset[str]]]:
        """(kind, lower-case name) -> (how it's held, names on the way), for one principal."""
        out: dict[tuple[str, str], tuple[str, frozenset[str]]] = {}

        def add(item: tuple[str, str], how: str, names: Iterable[str]) -> None:
            out.setdefault(item, (how, frozenset(n.lower() for n in names)))

        for name, how in self.roles.get(key, []):
            add(("roles", name.lower()), f"{name} ({how})", [name])
        for permission in sorted(self.permissions.get(key, ())):
            add(
                ("permissions", permission.lower()),
                f"{permission} (application permission)",
                [permission],
            )
        for group, chain in self._groups(key).items():
            name = self.group_names.get(group, group)
            through = " → ".join(chain)
            add(
                ("groups", name.lower()),
                f"{name} (group)" if len(chain) == 1 else f"{name} (via {through})",
                chain,
            )
            for role, how in self.roles.get(group, []):
                add(("roles", role.lower()), f"{role} ({how}, via {through})", [*chain, role])
        return out


def evaluate(rules: Sequence[Rule], holdings: Holdings) -> list[Match]:
    matches: list[Match] = []
    for key in sorted(holdings.labels):
        label, kind = holdings.labels[key]
        if kind == "group":
            continue  # groups are carriers; their members are judged
        held = holdings.effective(key)
        if not held:
            continue
        for rule in rules:
            sides: list[HeldSide] = []
            for side in rule.sides:
                found = [held[(k, v.lower())] for k, v in side.items() if (k, v.lower()) in held]
                if not found:
                    break
                through = frozenset().union(*(names for _how, names in found))
                sides.append(HeldSide(side.name, tuple(how for how, _ in found), through))
            else:
                matches.append(Match(rule, key, label, kind, tuple(sides)))
    return sorted(matches, key=lambda m: (m.rule.id, m.label))


def check_expectations(
    rules: Sequence[Rule],
    matches_by_fixture: Mapping[str, Sequence[Match]],
    resolve: Callable[[str], frozenset[str]] = lambda name: frozenset({name}),
) -> list[str]:
    """Problems with ``expect`` blocks: a holder that should match and doesn't, or the reverse.

    ``resolve`` turns a name in the rule into the labels it may have in a snapshot
    (people's display names are stored as salted tokens).
    """
    problems: list[str] = []
    for rule in rules:
        if rule.expect is None:
            continue
        matches = matches_by_fixture.get(rule.expect.fixture)
        if matches is None:
            problems.append(f"{rule.id}: fixture {rule.expect.fixture!r} isn't available.")
            continue
        hit = {m.label for m in matches if m.rule.id == rule.id}
        for name in rule.expect.match:
            if not (resolve(name) & hit):
                problems.append(f"{rule.id}: {name} should match and doesn't.")
        for name in rule.expect.no_match:
            if resolve(name) & hit:
                problems.append(f"{rule.id}: {name} matches and shouldn't.")
    return problems
