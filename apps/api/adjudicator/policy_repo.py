"""Evidence as code: the policy repository (v5 M3).

Pure. A policy repository is a folder of reviewed text files, normally a Git clone,
holding the configuration that decides a status:

    adjudicator-policy.toml      schema and tenant
    mappings/<framework>.toml    the approved check → control mappings for that framework
    exceptions.toml              risk acceptances, each with an id and an expiry
    freshness.toml               freshness windows that differ from the default
    checks/*.toml                custom checks (ADR 0034)
    sod/*.toml                   separation-of-duties rules (ADR 0031)

``read_repo`` turns the folder into a *policy document* (plain data, canonical), and
``render_repo`` turns a document back into the files, byte for byte as Adjudicator
writes them, so ``export → sync → export`` is the identity. ``diff`` compares two
documents and says in plain English what would change. Nothing here touches the
database or runs Git (``policy_store`` and ``policy_git`` do).
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, Literal

SCHEMA: Final = "adjudicator-policy/1"
ROOT_FILE: Final = "adjudicator-policy.toml"
EXCEPTIONS_FILE: Final = "exceptions.toml"
FRESHNESS_FILE: Final = "freshness.toml"
RULE_FOLDERS: Final = ("checks", "sod")
DEFAULT_FRESHNESS_DAYS: Final = 7
MAX_FILE_BYTES: Final = 512 * 1024
MAX_FILES: Final = 200
MAX_TEXT: Final = 2000
MAX_FRESHNESS_DAYS: Final = 3650

KEY = re.compile(r"^[a-z0-9][a-z0-9._-]{0,59}$")
EXCEPTION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,59}$")
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.toml$")
CHECK_REF = re.compile(r"^[a-z][a-z0-9_-]*:\S{1,110}$")
CONTROL_REF = re.compile(r"^\S{1,80}$")

Action = Literal["add", "change", "remove"]


class PolicyProblem(ValueError):
    """A policy repository that can't be used, with the file and the reason."""


@dataclass(frozen=True)
class Change:
    """One difference between two policy documents."""

    area: Literal["mapping", "exception", "freshness", "file"]
    key: str
    action: Action
    text: str


@dataclass
class Repo:
    """A policy document plus the text of its rule files (checks/ and sod/)."""

    doc: dict[str, Any]
    files: dict[str, str] = field(default_factory=dict)


# ----------------------------------------------------------------- helpers


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def iso(value: datetime) -> str:
    """Seconds precision, UTC, ``Z``: how exceptions are written and compared."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: Any, *, where: str) -> str:
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, date):
        return iso(datetime(value.year, value.month, value.day, tzinfo=UTC))
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
        else:
            return iso(parsed)
    raise PolicyProblem(f"{where}: give a date like 2027-01-31 or 2027-01-31T00:00:00Z.")


def _text(value: Any, *, where: str, required: bool = True, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise PolicyProblem(f"{where}: must be text.")
    clean = value.strip()
    if required and not clean:
        raise PolicyProblem(f"{where}: can't be empty.")
    if len(clean) > limit:
        raise PolicyProblem(f"{where}: keep it under {limit} characters.")
    return clean


def _only(table: Mapping[str, Any], allowed: set[str], *, where: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise PolicyProblem(
            f"{where}: unknown key {unknown[0]!r}. Allowed: {', '.join(sorted(allowed))}."
        )


def _load(path: Path, rel: str) -> dict[str, Any]:
    if path.is_symlink():
        raise PolicyProblem(f"{rel}: symbolic links aren't followed.")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise PolicyProblem(f"{rel}: larger than {MAX_FILE_BYTES // 1024} KB.")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise PolicyProblem(f"{rel}: not valid TOML ({error}).") from error


# ----------------------------------------------------------------- parsing


def parse_mappings(data: Mapping[str, Any], framework: str, rel: str) -> list[dict[str, str]]:
    _only(data, {"mapping"}, where=rel)
    rows = data.get("mapping", [])
    if not isinstance(rows, list):
        raise PolicyProblem(f"{rel}: use [[mapping]] tables.")
    out: dict[tuple[str, str], dict[str, str]] = {}
    for n, row in enumerate(rows, 1):
        where = f"{rel}, mapping {n}"
        if not isinstance(row, dict):
            raise PolicyProblem(f"{where}: must be a table.")
        _only(row, {"check", "control", "rationale"}, where=where)
        check = _text(row.get("check", ""), where=f"{where} check", limit=120)
        control = _text(row.get("control", ""), where=f"{where} control", limit=80)
        if not CHECK_REF.match(check):
            raise PolicyProblem(f"{where}: check {check!r} should look like maester:MT.1001.")
        if not CONTROL_REF.match(control):
            raise PolicyProblem(f"{where}: control {control!r} isn't a control ID.")
        rationale = _text(row.get("rationale", ""), where=f"{where} rationale", required=False)
        if (check, control) in out:
            raise PolicyProblem(f"{where}: {check} → {control} is listed twice.")
        out[(check, control)] = {"check": check, "control": control, "rationale": rationale}
    return [out[k] for k in sorted(out)]


def parse_exceptions(data: Mapping[str, Any], rel: str) -> list[dict[str, str]]:
    _only(data, {"exception"}, where=rel)
    rows = data.get("exception", [])
    if not isinstance(rows, list):
        raise PolicyProblem(f"{rel}: use [[exception]] tables.")
    out: dict[str, dict[str, str]] = {}
    keys = {"id", "framework", "control", "owner", "starts", "expires", "justification"}
    for n, row in enumerate(rows, 1):
        where = f"{rel}, exception {n}"
        if not isinstance(row, dict):
            raise PolicyProblem(f"{where}: must be a table.")
        _only(row, keys, where=where)
        ident = _text(row.get("id", ""), where=f"{where} id", limit=60)
        if not EXCEPTION_ID.match(ident):
            raise PolicyProblem(f"{where}: id {ident!r} should look like EXC-2026-01.")
        if ident in out:
            raise PolicyProblem(f"{where}: id {ident} is used twice.")
        framework = _text(row.get("framework", ""), where=f"{where} framework", limit=60)
        if not KEY.match(framework):
            raise PolicyProblem(f"{where}: framework {framework!r} isn't a framework key.")
        starts = parse_time(row.get("starts"), where=f"{where} starts")
        expires = parse_time(row.get("expires"), where=f"{where} expires")
        if expires <= starts:
            raise PolicyProblem(f"{where}: expires must be after starts.")
        out[ident] = {
            "id": ident,
            "framework": framework,
            "control": _text(row.get("control", ""), where=f"{where} control", limit=80),
            "owner": _text(row.get("owner", ""), where=f"{where} owner", limit=200),
            "starts": starts,
            "expires": expires,
            "justification": _text(row.get("justification", ""), where=f"{where} justification"),
        }
    return [out[k] for k in sorted(out)]


def parse_freshness(data: Mapping[str, Any], rel: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for framework, table in data.items():
        if not KEY.match(framework) or not isinstance(table, dict):
            raise PolicyProblem(f"{rel}: use one [framework-key] table per framework.")
        for control, days in table.items():
            where = f"{rel}, {framework} {control}"
            if isinstance(days, bool) or not isinstance(days, int):
                raise PolicyProblem(f"{where}: give a whole number of days.")
            if not 1 <= days <= MAX_FRESHNESS_DAYS:
                raise PolicyProblem(f"{where}: between 1 and {MAX_FRESHNESS_DAYS} days.")
            if days != DEFAULT_FRESHNESS_DAYS:
                out.setdefault(framework, {})[control] = days
    return {k: dict(sorted(v.items())) for k, v in sorted(out.items()) if v}


def read_repo(root: Path) -> Repo:
    """Read and validate a policy repository folder. Unknown files are ignored."""
    if not (root / ROOT_FILE).is_file():
        raise PolicyProblem(
            f"No {ROOT_FILE} in {root}. Start one with `adj policy export --repo {root}`."
        )
    head = _load(root / ROOT_FILE, ROOT_FILE)
    _only(head, {"schema", "tenant"}, where=ROOT_FILE)
    if head.get("schema") != SCHEMA:
        raise PolicyProblem(f"{ROOT_FILE}: schema must be {SCHEMA!r}.")
    tenant = _text(head.get("tenant", ""), where=f"{ROOT_FILE} tenant", limit=255)
    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "tenant": tenant.lower(),
        "mappings": {},
        "exceptions": [],
        "freshness": {},
        "files": {},
    }
    mapping_dir = root / "mappings"
    if mapping_dir.is_dir():
        for path in sorted(mapping_dir.glob("*.toml")):
            framework = path.stem
            if not KEY.match(framework):
                raise PolicyProblem(f"mappings/{path.name}: name it after a framework key.")
            rel = f"mappings/{path.name}"
            doc["mappings"][framework] = parse_mappings(_load(path, rel), framework, rel)
    if (root / EXCEPTIONS_FILE).is_file():
        doc["exceptions"] = parse_exceptions(
            _load(root / EXCEPTIONS_FILE, EXCEPTIONS_FILE), EXCEPTIONS_FILE
        )
    if (root / FRESHNESS_FILE).is_file():
        doc["freshness"] = parse_freshness(
            _load(root / FRESHNESS_FILE, FRESHNESS_FILE), FRESHNESS_FILE
        )
    files: dict[str, str] = {}
    for folder in RULE_FOLDERS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.toml")):
            rel = f"{folder}/{path.name}"
            if not FILE_NAME.match(path.name):
                raise PolicyProblem(f"{rel}: use letters, digits, '.', '_' and '-' in file names.")
            _load(path, rel)  # valid TOML; the check and rule loaders validate the rest
            files[rel] = path.read_text(encoding="utf-8")
    if len(files) > MAX_FILES:
        raise PolicyProblem(f"More than {MAX_FILES} rule files.")
    doc["files"] = {rel: sha256_text(text) for rel, text in sorted(files.items())}
    return Repo(doc=doc, files=files)


# --------------------------------------------------------------- rendering


def _str(value: str) -> str:
    out = ['"']
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def render_repo(repo: Repo) -> dict[str, str]:
    """The repository's files (relative path → text), exactly as Adjudicator writes them."""
    doc = repo.doc
    files: dict[str, str] = {
        ROOT_FILE: (
            "# Adjudicator policy repository. Review changes here; apply them with\n"
            "# `adj policy plan` and `adj policy sync` (docs/policy-repository.md).\n"
            f"schema = {_str(SCHEMA)}\n"
            f"tenant = {_str(doc['tenant'])}\n"
        )
    }
    for framework, rows in sorted(doc["mappings"].items()):
        lines = [
            f"# Approved mappings for {framework}. A mapping missing here is rejected on sync.",
        ]
        for row in rows:
            lines += [
                "",
                "[[mapping]]",
                f"check = {_str(row['check'])}",
                f"control = {_str(row['control'])}",
                f"rationale = {_str(row['rationale'])}",
            ]
        files[f"mappings/{framework}.toml"] = "\n".join(lines) + "\n"
    lines = ["# Exceptions (risk acceptances). One missing here is ended on sync."]
    for row in doc["exceptions"]:
        lines += ["", "[[exception]]"] + [
            f"{key} = {_str(row[key])}"
            for key in ("id", "framework", "control", "owner", "starts", "expires", "justification")
        ]
    files[EXCEPTIONS_FILE] = "\n".join(lines) + "\n"
    lines = [f"# Freshness windows in days. Controls not listed use {DEFAULT_FRESHNESS_DAYS}."]
    for framework, table in sorted(doc["freshness"].items()):
        lines += ["", f"[{framework}]"]
        lines += [f"{_str(ref)} = {days}" for ref, days in sorted(table.items())]
    files[FRESHNESS_FILE] = "\n".join(lines) + "\n"
    files.update(repo.files)
    return dict(sorted(files.items()))


def write_repo(root: Path, repo: Repo) -> list[str]:
    """Write the rendered files under ``root``. Returns the relative paths written."""
    written = []
    for rel, text in render_repo(repo).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(rel)
    return written


# -------------------------------------------------------------------- diff


def _mapping_text(framework: str, row: Mapping[str, str]) -> str:
    return f"{row['check']} → {framework} {row['control']}"


def diff(current: Mapping[str, Any], desired: Mapping[str, Any]) -> list[Change]:
    """What changes to make ``current`` equal ``desired``, in plain English.

    Mappings are compared only for frameworks ``desired`` manages (has a file for);
    exceptions, freshness windows and rule files are compared in full.
    """
    changes: list[Change] = []
    for framework in sorted(desired["mappings"]):
        want = {(r["check"], r["control"]): r for r in desired["mappings"][framework]}
        have = {(r["check"], r["control"]): r for r in current["mappings"].get(framework, [])}
        for key in sorted(set(want) | set(have)):
            name = f"{framework}:{key[0]}:{key[1]}"
            if key not in have:
                text = f"Mapping {_mapping_text(framework, want[key])}: approve."
                changes.append(Change("mapping", name, "add", text))
            elif key not in want:
                label = _mapping_text(framework, have[key])
                text = f"Mapping {label}: reject (not in the repository)."
                changes.append(Change("mapping", name, "remove", text))
            elif want[key]["rationale"] != have[key]["rationale"]:
                text = f"Mapping {_mapping_text(framework, want[key])}: rationale changes."
                changes.append(Change("mapping", name, "change", text))
    want_exc = {r["id"]: r for r in desired["exceptions"]}
    have_exc = {r["id"]: r for r in current["exceptions"]}
    for ident in sorted(set(want_exc) | set(have_exc)):
        row = want_exc.get(ident) or have_exc[ident]
        label = f"Exception {ident} ({row['framework']} {row['control']})"
        if ident not in have_exc:
            text = f"{label}: add, until {row['expires'][:10]}."
            changes.append(Change("exception", ident, "add", text))
        elif ident not in want_exc:
            text = f"{label}: end now (not in the repository)."
            changes.append(Change("exception", ident, "remove", text))
        else:
            fields = [
                k
                for k in ("framework", "control", "owner", "starts", "expires", "justification")
                if want_exc[ident][k] != have_exc[ident][k]
            ]
            if fields:
                detail = ", ".join(
                    f"{k} {have_exc[ident][k][:10]} → {want_exc[ident][k][:10]}"
                    if k in ("starts", "expires")
                    else k
                    for k in fields
                )
                text = f"{label}: replace ({detail})."
                changes.append(Change("exception", ident, "change", text))
    frameworks = sorted(set(desired["freshness"]) | set(current["freshness"]))
    for framework in frameworks:
        want_f = desired["freshness"].get(framework, {})
        have_f = current["freshness"].get(framework, {})
        for ref in sorted(set(want_f) | set(have_f)):
            old = have_f.get(ref, DEFAULT_FRESHNESS_DAYS)
            new = want_f.get(ref, DEFAULT_FRESHNESS_DAYS)
            if old != new:
                text = f"Freshness {framework} {ref}: {old} → {new} days."
                changes.append(Change("freshness", f"{framework}:{ref}", "change", text))
    for rel in sorted(set(desired["files"]) | set(current["files"])):
        if rel not in current["files"]:
            changes.append(Change("file", rel, "add", f"Rule file {rel}: add."))
        elif rel not in desired["files"]:
            changes.append(Change("file", rel, "remove", f"Rule file {rel}: remove."))
        elif desired["files"][rel] != current["files"][rel]:
            changes.append(Change("file", rel, "change", f"Rule file {rel}: update."))
    return changes


def summary(changes: Sequence[Change]) -> str:
    if not changes:
        return "No changes: Adjudicator already matches the repository."
    counts: dict[str, int] = {}
    for change in changes:
        counts[change.area] = counts.get(change.area, 0) + 1
    names = {
        "mapping": "mapping",
        "exception": "exception",
        "freshness": "freshness window",
        "file": "rule file",
    }
    parts = [f"{n} {names[a]}{'' if n == 1 else 's'}" for a, n in sorted(counts.items())]
    return f"{len(changes)} change{'' if len(changes) == 1 else 's'}: {', '.join(parts)}."
