import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aftermath.cli import app
from aftermath.collectors import take_snapshot
from aftermath.compare import compare
from aftermath.storage import Store


def git(*arguments: str) -> None:
    identity = ("-c", "user.name=test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *arguments], check=True, capture_output=True)


@pytest.fixture
def project(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = home / "project"
    git("init", str(project))
    monkeypatch.chdir(project)
    git("commit", "--allow-empty", "-m", "first")
    git("worktree", "add", "../old")
    return project


def test_forgotten_worktree_is_reported(project: Path, store: Store) -> None:
    before = take_snapshot(store, "test")
    git("worktree", "add", "../fix")
    (project.parent / "fix/notes.txt").write_text("not saved")
    (project.parent / "old/notes.txt").write_text("work in a known worktree")
    after = take_snapshot(store, "test", before)

    [change] = compare(before, after, ["git worktree add ../fix", "make fix"])

    assert (change.kind, Path(change.name).name) == ("added", "fix")
    assert change.after == {"branch": "fix", "uncommitted": True}
    assert change.evidence == "git worktree add ../fix"


@pytest.mark.parametrize("with_git", [True, False])
def test_removed_worktree_is_reported(
    project: Path, store: Store, monkeypatch: pytest.MonkeyPatch, with_git: bool
) -> None:
    # The agent may even remove the worktree that it was started in.
    monkeypatch.chdir(project.parent / "old")
    before = take_snapshot(store, "test")
    monkeypatch.chdir(project)
    if with_git:
        git("worktree", "remove", "../old")
    else:
        shutil.rmtree(project.parent / "old")

    changes = compare(before, take_snapshot(store, "test", before))

    assert [(change.kind, Path(change.name).name) for change in changes] == [("removed", "old")]


def test_broken_repository_is_not_treated_as_empty(project: Path, store: Store) -> None:
    before = take_snapshot(store, "test")
    shutil.rmtree(project / ".git")

    after = take_snapshot(store, "test", before)

    assert "worktrees" in after.unavailable
    assert compare(before, after) == []


def test_repository_that_git_refuses_to_read_is_reported(project: Path, store: Store) -> None:
    (project / ".git/config").write_text("[broken")

    assert "worktrees" in take_snapshot(store, "test").unavailable


def test_check_names_the_worktree_and_undo_keeps_it(project: Path) -> None:
    def aftermath(*arguments: str) -> str:
        return CliRunner().invoke(app, arguments).output

    aftermath("snap")
    git("worktree", "add", "../fix")
    (project.parent / "fix/notes.txt").write_text("not saved")

    assert "fix [fix], has uncommitted changes" in aftermath("check")
    assert "git worktree remove" in aftermath("undo").replace("\n", " ")
    assert (project.parent / "fix/notes.txt").exists()
