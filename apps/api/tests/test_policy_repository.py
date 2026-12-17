"""Evidence as code: the policy repository (v5 M3)."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.models import ControlException, LedgerEntry, Mapping, PolicySync, Tenant
from adjudicator.policy_git import GitState, PolicyGitProblem, read_state
from adjudicator.policy_repo import (
    PolicyProblem,
    Repo,
    diff,
    read_repo,
    render_repo,
    sha256_text,
    summary,
    write_repo,
)
from adjudicator.policy_store import current, drift, plan, sync

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git isn't installed")
WHO = ["-c", "user.name=Fictional Reviewer", "-c", "user.email=reviewer@harbourline.example"]


def git(root: Path, *args: str) -> str:
    assert GIT is not None
    done = subprocess.run(
        [GIT, "-C", str(root), *WHO, *args], capture_output=True, text=True, check=True
    )
    return done.stdout


def commit(root: Path, message: str) -> str:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD").strip()


def minimal(root: Path, body: dict[str, str]) -> Path:
    files = {
        "adjudicator-policy.toml": (
            'schema = "adjudicator-policy/1"\ntenant = "harbourline.example"\n'
        )
    }
    files.update(body)
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


# ----------------------------------------------------------------- pure


def test_read_render_is_the_identity(tmp_path: Path) -> None:
    root = minimal(
        tmp_path,
        {
            "mappings/nist-csf-2.toml": (
                '[[mapping]]\ncheck = "maester:MT.1001"\ncontrol = "PR.AA-03"\n'
                'rationale = "Requires MFA \\"for all\\"\\nusers."\n'
            ),
            "exceptions.toml": (
                '[[exception]]\nid = "EXC-1"\nframework = "nist-csf-2"\ncontrol = "PR.AA-03"\n'
                'owner = "IT lead (fictional)"\nstarts = 2026-11-01\n'
                "expires = 2027-01-31T00:00:00Z\n"
                'justification = "Tablets."\n'
            ),
            "freshness.toml": '[nist-csf-2]\n"GV.PO-01" = 90\n"PR.AA-03" = 7\n',
            "checks/ours.toml": "# ours\n",
        },
    )
    repo = read_repo(root)
    assert repo.doc["exceptions"][0]["starts"] == "2026-11-01T00:00:00Z"
    assert repo.doc["freshness"] == {"nist-csf-2": {"GV.PO-01": 90}}  # the default is dropped
    assert repo.doc["files"] == {"checks/ours.toml": sha256_text("# ours\n")}
    rendered = render_repo(repo)
    out = tmp_path / "again"
    write_repo(out, repo)
    assert read_repo(out).doc == repo.doc
    assert render_repo(read_repo(out)) == rendered  # canonical: a second pass changes nothing


@pytest.mark.parametrize(
    ("rel", "text", "message"),
    [
        ("exceptions.toml", '[[exception]]\nid = "x"\nfoo = 1\n', "unknown key 'foo'"),
        (
            "exceptions.toml",
            '[[exception]]\nid = "E1"\nframework = "nist-csf-2"\ncontrol = "A"\nowner = "o"\n'
            'starts = 2027-01-01\nexpires = 2026-01-01\njustification = "j"\n',
            "expires must be after starts",
        ),
        (
            "mappings/nist-csf-2.toml",
            '[[mapping]]\ncheck = "maester:MT.1"\ncontrol = "A"\n\n[[mapping]]\n'
            'check = "maester:MT.1"\ncontrol = "A"\n',
            "listed twice",
        ),
        (
            "mappings/nist-csf-2.toml",
            '[[mapping]]\ncheck = "MT.1"\ncontrol = "A"\n',
            "should look like",
        ),
        ("freshness.toml", '[nist-csf-2]\n"A" = 0\n', "between 1 and"),
        ("freshness.toml", "not toml = = 1\n", "not valid TOML"),
    ],
)
def test_bad_files_are_refused_with_the_reason(
    tmp_path: Path, rel: str, text: str, message: str
) -> None:
    with pytest.raises(PolicyProblem, match=message):
        read_repo(minimal(tmp_path, {rel: text}))


def test_no_root_file_says_how_to_start(tmp_path: Path) -> None:
    with pytest.raises(PolicyProblem, match="adj policy export"):
        read_repo(tmp_path)


def test_diff_in_plain_english() -> None:
    base = {
        "mappings": {"nist-csf-2": [{"check": "maester:MT.1", "control": "A", "rationale": "r"}]},
        "exceptions": [
            {
                "id": "E1",
                "framework": "nist-csf-2",
                "control": "A",
                "owner": "o",
                "starts": "2026-11-01T00:00:00Z",
                "expires": "2026-12-31T00:00:00Z",
                "justification": "j",
            }
        ],
        "freshness": {},
        "files": {"checks/a.toml": "1"},
    }
    want = json.loads(json.dumps(base))
    want["mappings"]["nist-csf-2"] = [
        {"check": "custom:CHK-X-01", "control": "B", "rationale": "r"}
    ]
    want["exceptions"][0]["expires"] = "2027-01-31T00:00:00Z"
    want["freshness"] = {"nist-csf-2": {"A": 30}}
    want["files"] = {"checks/a.toml": "2", "sod/b.toml": "3"}
    lines = [c.text for c in diff(base, want)]
    assert lines == [
        "Mapping custom:CHK-X-01 → nist-csf-2 B: approve.",
        "Mapping maester:MT.1 → nist-csf-2 A: reject (not in the repository).",
        "Exception E1 (nist-csf-2 A): replace (expires 2026-12-31 → 2027-01-31).",
        "Freshness nist-csf-2 A: 7 → 30 days.",
        "Rule file checks/a.toml: update.",
        "Rule file sod/b.toml: add.",
    ]
    assert summary(diff(base, want)) == (
        "6 changes: 1 exception, 2 rule files, 1 freshness window, 2 mappings."
    )
    assert diff(base, base) == []
    # A framework the repository doesn't manage is left alone.
    assert (
        diff(
            {
                **base,
                "mappings": {
                    "cis-m365": [{"check": "maester:MT.9", "control": "1.1", "rationale": ""}]
                },
            },
            {**base, "mappings": {}},
        )
        == []
    )


# ------------------------------------------------------------------ git


@needs_git
def test_git_state_reads_head_dirty_and_history(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    with pytest.raises(PolicyGitProblem, match="no commits"):
        read_state(tmp_path)
    (tmp_path / "a.txt").write_text("1")
    first = commit(tmp_path, "First")
    (tmp_path / "a.txt").write_text("2")
    second = commit(tmp_path, "Second")
    state = read_state(tmp_path, since=first)
    assert state.head.sha == second and state.head.author == "Fictional Reviewer"
    assert [c.subject for c in state.commits] == ["Second"] and not state.dirty
    (tmp_path / "b.txt").write_text("untracked")
    assert read_state(tmp_path).dirty
    assert [c.subject for c in read_state(tmp_path, since="0" * 40).commits] == ["Second", "First"]
    with pytest.raises(PolicyGitProblem, match="isn't a usable Git repository"):
        read_state(tmp_path / "nowhere")


# ---------------------------------------------------------------- store


def _db(engine: Engine, data_dir: Path) -> tuple[Session, Tenant]:
    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_exceptions(session, data_dir)
    tenant = session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).first()
    assert tenant is not None
    return session, tenant


def _sync(
    session: Session, root: Path, data_dir: Path, *, since: str | None = None, now: datetime = NOW
):
    return sync(
        session,
        read_repo(root),
        read_state(root, since=since),
        data_dir=data_dir,
        catalog_dir=get_settings().catalog_dir,
        now=now,
    )


@needs_git
def test_round_trip_changes_ledger_and_drift(
    engine: Engine, data_dir: Path, tmp_path: Path
) -> None:
    session, tenant = _db(engine, data_dir)
    root = tmp_path / "policy"
    early = datetime(2026, 11, 2, tzinfo=UTC)  # the story's exception is still running
    write_repo(root, current(session, tenant, data_dir, now=early))
    git(root, "init", "-q")
    first = commit(root, "Start from Adjudicator's settings")
    catalog = get_settings().catalog_dir
    assert (
        plan(session, read_repo(root), data_dir=data_dir, catalog_dir=catalog, now=early).changes
        == []
    )
    start = _sync(session, root, data_dir, now=early)
    assert start.sync is not None and start.sync.commit_sha == first and start.changes == []
    [ui_exc] = read_repo(root).doc["exceptions"]
    assert ui_exc["id"].startswith("UI-")

    # A reviewed change: drop a mapping, add the team's check and mapping, renew the
    # exception under a repository id, and widen a freshness window.
    mf = root / "mappings" / "nist-csf-2.toml"
    blocks = mf.read_text().split("\n\n")
    dropped = blocks[1]
    mf.write_text(
        "\n\n".join([blocks[0], *blocks[2:]]).rstrip("\n") + "\n\n[[mapping]]\n"
        'check = "custom:CHK-HL-01"\ncontrol = "PR.AA-05"\nrationale = "Our own check."\n'
    )
    (root / "checks").mkdir()
    shutil.copy(
        demo.POLICY_FIXTURE_DIR / "checks" / "harbourline.toml",
        root / "checks" / "harbourline.toml",
    )
    (root / "freshness.toml").write_text('[nist-csf-2]\n"GV.PO-01" = 90\n')
    (root / "exceptions.toml").write_text(
        '[[exception]]\nid = "EXC-2026-02"\nframework = "cisa-scuba"\ncontrol = "MS.AAD.1.1v1"\n'
        'owner = "IT lead (fictional)"\nstarts = 2026-11-20\nexpires = 2027-01-31\n'
        'justification = "Scanner replaced in January."\n'
    )
    # Uncommitted: refused, because the ledger records the commit.
    with pytest.raises(PolicyProblem, match="uncommitted"):
        _sync(session, root, data_dir, since=first, now=NOW)
    second = commit(root, "Renew the exception; add our check")
    later = datetime(2026, 11, 20, 12, tzinfo=UTC)
    planned = plan(session, read_repo(root), data_dir=data_dir, catalog_dir=catalog, now=later)
    assert planned.problems == []
    texts = [c.text for c in planned.changes]
    assert "Mapping custom:CHK-HL-01 → nist-csf-2 PR.AA-05: approve." in texts
    assert (
        f"Exception {ui_exc['id']} (cisa-scuba MS.AAD.1.1v1): end now (not in the repository)."
        in texts
    )
    assert "Freshness nist-csf-2 GV.PO-01: 7 → 90 days." in texts
    assert "Rule file checks/harbourline.toml: add." in texts
    done = _sync(session, root, data_dir, since=first, now=later)
    assert done.sync is not None and len(done.changes) == len(planned.changes)

    # Nothing deleted: the dropped mapping is rejected, the old exception ended.
    check_ref = dropped.split('check = "')[1].split('"')[0]
    rejected = session.scalars(select(Mapping).where(Mapping.check_ref == check_ref)).all()
    assert any(
        m.status == "rejected" and "not in the repository" in (m.decision_note or "")
        for m in rejected
    )
    excs = session.scalars(
        select(ControlException).where(ControlException.tenant_id == tenant.id)
    ).all()
    assert len(excs) == 2 and {e.policy_key for e in excs} == {None, "EXC-2026-02"}
    assert (data_dir / "checks" / "harbourline.toml").is_file()

    entries = {
        e.entry_type: e for e in session.scalars(select(LedgerEntry).order_by(LedgerEntry.seq))
    }
    synced = entries["policy.synced"].payload
    assert synced["commit"] == second and synced["author"] == "Fictional Reviewer"
    assert synced["commitsSincePreviousSync"] == 1 and synced["changeCount"] == len(planned.changes)
    assert entries["exception.ended"].payload["reason"] == "Not in the policy repository."
    assert "email" not in json.dumps(synced).lower()

    # Round trip: the database exported again equals the repository.
    frameworks = sorted(read_repo(root).doc["mappings"])
    assert render_repo(
        current(session, tenant, data_dir, now=later, frameworks=frameworks)
    ) == render_repo(read_repo(root))
    assert drift(session, tenant, data_dir, now=later) == []
    # Same commit, nothing new: no second sync.
    assert _sync(session, root, data_dir, since=second, now=later).sync is None

    # A change made in the UI meanwhile shows as drift.
    from adjudicator.dockets import create_exception, get_control, get_framework

    framework = get_framework(session, "nist-csf-2")
    create_exception(
        session,
        tenant=tenant,
        framework=framework,
        control=get_control(session, framework, "PR.AA-03"),
        justification="Tablets.",
        owner_name="Practice manager (fictional)",
        expires_at=datetime(2027, 2, 1, tzinfo=UTC),
        now=later,
        actor="tests",
        data_dir=data_dir,
    )
    [line] = drift(session, tenant, data_dir, now=later) or []
    assert line.endswith("(nist-csf-2 PR.AA-03): added in Adjudicator, not in the repository.")

    # A rule file removed from the repository is moved aside, never deleted.
    (root / "checks" / "harbourline.toml").unlink()
    mf.write_text(
        mf.read_text().replace(
            '\n[[mapping]]\ncheck = "custom:CHK-HL-01"\ncontrol = "PR.AA-05"\n'
            'rationale = "Our own check."\n',
            "",
        )
    )
    commit(root, "Drop our check")
    _sync(session, root, data_dir, since=second, now=later)
    assert not (data_dir / "checks" / "harbourline.toml").exists()
    assert list((data_dir / "checks" / ".removed").glob("harbourline.*.toml"))


@needs_git
def test_problems_stop_a_sync(engine: Engine, data_dir: Path, tmp_path: Path) -> None:
    session, _tenant = _db(engine, data_dir)
    root = minimal(
        tmp_path,
        {
            "mappings/nist-csf-2.toml": (
                '[[mapping]]\ncheck = "maester:MT.9999"\ncontrol = "XX.YY-99"\nrationale = "r"\n'
            ),
            "freshness.toml": '[nist-csf-2]\n"NOPE" = 30\n',
            "checks/bad.toml": '[[check]]\nid = "bad"\n',
        },
    )
    git(root, "init", "-q")
    commit(root, "Broken")
    planned = plan(
        session, read_repo(root), data_dir=data_dir, catalog_dir=get_settings().catalog_dir, now=NOW
    )
    joined = "\n".join(planned.problems)
    for expected in (
        "has no control XX.YY-99",
        "no check maester:MT.9999 is known",
        "has no control NOPE",
        "Custom checks:",
    ):
        assert expected in joined
    with pytest.raises(PolicyProblem, match="Fix these first"):
        _sync(session, root, data_dir)
    assert session.scalars(select(PolicySync)).first() is None


def test_a_repository_for_another_tenant_is_refused(
    engine: Engine, data_dir: Path, tmp_path: Path
) -> None:
    session, _ = _db(engine, data_dir)
    root = minimal(
        tmp_path,
        {
            "adjudicator-policy.toml": (
                'schema = "adjudicator-policy/1"\ntenant = "elsewhere.example"\n'
            )
        },
    )
    with pytest.raises(PolicyProblem, match="No tenant with the domain"):
        plan(
            session,
            read_repo(root),
            data_dir=data_dir,
            catalog_dir=get_settings().catalog_dir,
            now=NOW,
        )


# ------------------------------------------------------------- demo, API, writ, CLI


def _demo(engine: Engine, data_dir: Path) -> tuple[Session, Tenant]:
    session, tenant = _db(engine, data_dir)
    assert demo.seed_policy(session, data_dir) == 2
    assert demo.seed_policy(session, data_dir) == 0  # idempotent
    return session, tenant


def test_demo_story_api(client: object, engine: Engine, data_dir: Path) -> None:
    from fastapi.testclient import TestClient

    assert isinstance(client, TestClient)
    _demo(engine, data_dir)
    body = client.get("/api/policy").json()
    assert body["managed"] is True
    newest, first = body["syncs"]
    assert newest["author"] == "Compliance reviewer (fictional)" and len(newest["commits"]) == 3
    assert (
        "Exception EXC-2027-01 (cisa-scuba MS.EXO.4.1v1): add, until 2027-03-31."
        in newest["changes"]
    )
    assert not any("end now" in line for line in newest["changes"])  # the story's own runs on
    assert first["changes"] == []
    [line] = body["drift"]
    assert "(nist-csf-2 PR.AA-03): added in Adjudicator, not in the repository." in line


def test_writ_carries_the_commit_history(engine: Engine, data_dir: Path) -> None:
    import io
    import zipfile

    from adjudicator.dockets import get_framework
    from adjudicator.writ import export_writ, parse_period

    session, tenant = _demo(engine, data_dir)
    exported = export_writ(
        session,
        data_dir=data_dir,
        tenant=tenant,
        framework=get_framework(session, "nist-csf-2"),
        period=parse_period("2026-11-01", "2026-11-29", today=datetime(2026, 11, 30).date()),
        include_raw=False,
        actor="tests",
        now=NOW,
    )
    with zipfile.ZipFile(io.BytesIO(exported.data)) as archive:
        policy = json.loads(archive.read("configuration/policy-repository.json"))
        summary_html = archive.read("summary.html").decode("utf-8")
    assert [s["author"] for s in policy["syncs"]] == [
        "IT lead (fictional)",
        "Compliance reviewer (fictional)",
    ]
    assert policy["syncs"][1]["commits"][2]["subject"].startswith("Add our own check")
    assert len(policy["driftAtExport"]) == 1
    assert 'id="policy"' in summary_html and "Merge pull request #2" in summary_html


@needs_git
def test_cli_export_plan_sync_drift(
    engine: Engine, data_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main

    _db(engine, data_dir)
    root = tmp_path / "policy"
    assert main(["policy", "export", "--repo", str(root)]) == 0
    assert main(["policy", "export", "--repo", str(root)]) == 1  # won't overwrite without --force
    git(root, "init", "-q")
    commit(root, "Start")
    assert main(["policy", "plan", "--repo", str(root)]) == 0
    assert main(["policy", "sync", "--repo", str(root)]) == 0
    assert main(["policy", "drift", "--fail-on-drift"]) == 0
    out = capsys.readouterr().out
    assert "No changes: Adjudicator already matches the repository." in out
    assert "Ledgered as policy.synced." in out and "No drift." in out


def test_git_state_from_plain_data() -> None:
    state = GitState.of(
        {"sha": "a" * 40, "author": "A", "committedAt": "2026-11-01T00:00:00Z", "subject": "s"}, []
    )
    assert state.head.as_dict()["sha"] == "a" * 40 and not state.dirty
    assert isinstance(Repo(doc={}), Repo)
