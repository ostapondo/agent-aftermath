import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aftermath.actions import describe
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

    changes = compare(
        before, after, [describe("", "git worktree add ../fix", 1), describe("", "make fix", 2)]
    )
    # Other programs of whoever runs the tests may open ports meanwhile.
    [change] = [change for change in changes if change.source != "processes"]

    assert (change.kind, Path(change.name).name) == ("added", "fix")
    assert change.after == {"branch": "fix", "uncommitted": True}
    assert change.mentioned_at == 1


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

    found = [(c.kind, Path(c.name).name) for c in changes if c.source != "processes"]
    assert found == [("removed", "old")]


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


def test_worktree_of_a_repository_created_during_the_session_is_reported(
    home: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("new", "other"):
        (home / name).mkdir()
    monkeypatch.chdir(home / "new")
    before = take_snapshot(store, "test")
    for name in ("new", "other"):
        monkeypatch.chdir(home / name)
        git("init")
        git("commit", "--allow-empty", "-m", "first")
        git("worktree", "add", f"../fix-{name}")

    # The agent is in another repository now, which is not the one of the session.
    changes = compare(before, take_snapshot(store, "test", before))

    assert [Path(c.name).name for c in changes if c.source == "worktrees"] == ["fix-new"]


@pytest.mark.parametrize("place", ["../old", "inside"])
def test_broken_worktree_does_not_hide_the_others(project: Path, store: Store, place: str) -> None:
    if place == "inside":
        git("worktree", "add", "inside")
    (project / place / ".git").unlink()
    before = take_snapshot(store, "test")
    git("worktree", "add", "../fix")
    after = take_snapshot(store, "test", before)

    broken = str((project / place).resolve())
    assert "its .git file is missing" in after.sources["worktrees"][broken]["unreadable"]
    changes = [c for c in compare(before, after) if c.source == "worktrees"]
    assert [Path(change.name).name for change in changes] == ["fix"]


def test_worktrees_are_listed_from_a_folder_that_is_gone(
    project: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project.parent / "old")
    before = take_snapshot(store, "test")
    git("worktree", "add", "../fix")
    git("-C", str(project), "worktree", "remove", "--force", "../old")

    changes = compare(before, take_snapshot(store, "test", before))

    found = [(c.kind, Path(c.name).name) for c in changes if c.source == "worktrees"]
    assert found == [("added", "fix"), ("removed", "old")]


def test_damaged_repository_is_reported(project: Path, store: Store) -> None:
    (project / ".git/HEAD").unlink()

    assert "worktrees" in take_snapshot(store, "test").unavailable


def test_untracked_files_count_even_if_git_hides_them(project: Path, store: Store) -> None:
    git("config", "status.showUntrackedFiles", "no")
    (project.parent / "old/notes.txt").write_text("not saved")

    [item] = take_snapshot(store, "test").sources["worktrees"].values()

    assert item["uncommitted"]
