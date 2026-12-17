"""Read-only Git facts about a policy repository (v5 M3).

Runs ``git`` with fixed arguments (no shell, no user-supplied options) to read the
current commit, whether the working tree is clean, and the commits since the last
sync. It never writes to the repository and never reaches the network. Author emails
are not kept: change control needs who and when, and the name is enough.
"""

from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404: fixed git arguments, no shell
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
MAX_COMMITS: Final = 200
MAX_SUBJECT: Final = 300
_SEP: Final = "\x1f"


class PolicyGitProblem(RuntimeError):
    """Git isn't available or the folder isn't a usable Git repository."""


@dataclass(frozen=True)
class Commit:
    sha: str
    author: str
    committed_at: str
    subject: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "author": self.author,
            "committedAt": self.committed_at,
            "subject": self.subject,
        }


@dataclass(frozen=True)
class GitState:
    """The repository's HEAD, whether it has uncommitted changes, and recent history."""

    head: Commit
    dirty: bool
    commits: tuple[Commit, ...]  # newest first, since the previous sync (or recent)

    @classmethod
    def of(
        cls, head: dict[str, str], commits: list[dict[str, str]], dirty: bool = False
    ) -> GitState:
        """For fixtures and the demo: a state from plain data."""

        def one(c: dict[str, str]) -> Commit:
            return Commit(c["sha"], c["author"], c["committedAt"], c["subject"])

        return cls(head=one(head), dirty=dirty, commits=tuple(one(c) for c in commits))


def _git(root: Path, *args: str) -> str:
    exe = shutil.which("git")
    if exe is None:
        raise PolicyGitProblem("Git isn't installed or isn't on PATH.")
    try:
        done = subprocess.run(  # noqa: S603  # nosec B603: fixed arguments, no shell
            [exe, "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PolicyGitProblem(f"Git didn't run: {error}") from error
    if done.returncode != 0:
        message = (done.stderr or done.stdout).strip().splitlines()
        raise PolicyGitProblem(
            f"{root} isn't a usable Git repository ({message[0] if message else 'git failed'})."
        )
    return done.stdout


_FORMAT: Final = _SEP.join(["%H", "%an", "%cI", "%s"])


def _parse(lines: str) -> list[Commit]:
    commits = []
    for line in lines.splitlines():
        parts = line.split(_SEP)
        if len(parts) != 4 or not SHA.match(parts[0]):
            continue
        commits.append(Commit(parts[0], parts[1].strip(), parts[2], parts[3].strip()[:MAX_SUBJECT]))
    return commits


def read_state(root: Path, *, since: str | None = None) -> GitState:
    """HEAD, cleanliness and commits after ``since`` (a previous sync's commit)."""
    _git(root, "rev-parse", "--is-inside-work-tree")
    try:
        head = _parse(_git(root, "log", "-1", f"--format={_FORMAT}"))
    except PolicyGitProblem:
        head = []
    if not head:
        raise PolicyGitProblem(f"{root} has no commits yet. Commit the policy files first.")
    dirty = bool(_git(root, "status", "--porcelain", "--untracked-files=normal").strip())
    commits: list[Commit] = []
    if since and SHA.match(since) and since != head[0].sha:
        try:
            _git(root, "merge-base", "--is-ancestor", since, head[0].sha)
        except PolicyGitProblem:
            since = None  # history was rewritten or it's another repository: show recent
        else:
            commits = _parse(
                _git(
                    root,
                    "log",
                    f"--max-count={MAX_COMMITS}",
                    f"--format={_FORMAT}",
                    f"{since}..HEAD",
                )
            )
    if not since:
        commits = _parse(_git(root, "log", f"--max-count={MAX_COMMITS}", f"--format={_FORMAT}"))
    return GitState(head=head[0], dirty=dirty, commits=tuple(commits))
