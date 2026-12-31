import os
import time
from pathlib import Path

import pytest

from aftermath.actions import describe
from aftermath.collectors import files
from aftermath.compare import compare, unreadable_sources
from aftermath.models import Change, Item, Snapshot
from aftermath.storage import Store


def packages(**versions: str) -> Snapshot:
    return Snapshot(100, {"npm": {name: {"version": v} for name, v in versions.items()}})


def process(started_at: float) -> Snapshot:
    item: Item = {"pid": 1, "command": "x", "ports": [80], "started_at": started_at}
    return Snapshot(200, {"processes": {"1@1": item}})


def test_added_changed_and_removed() -> None:
    changes = compare(packages(a="1", b="1", c="1"), packages(b="2", c="1", d="1"))

    assert [(c.name, c.kind) for c in changes] == [
        ("a", "removed"),
        ("b", "changed"),
        ("d", "added"),
    ]


def test_unreadable_source_reports_no_changes() -> None:
    after = Snapshot(200, {}, {"npm": "broken"})

    assert compare(packages(a="1"), after) == []


@pytest.mark.parametrize(("started_at", "expected"), [(150, 1), (99, 1), (50, 0)])
def test_only_processes_started_later_count(started_at: float, expected: int) -> None:
    before = Snapshot(100, {"processes": {}})

    assert len(compare(before, process(started_at))) == expected


@pytest.mark.parametrize(
    ("action", "matches"),
    [
        ("npm install -g eslint", True),
        ("npm install -g eslint@9", True),
        ("npm install -g eslint-config", False),
        ("npm install -g @scope/eslint-x", False),
        ("cat eslint.config.js", False),
        ("npm install -g \\\n  eslint", True),
        ("npm i -g 'eslint@^9' --registry x", True),
    ],
)
def test_package_is_linked_to_its_command(action: str, matches: bool) -> None:
    [change] = compare(packages(), packages(eslint="9"), [describe("", action, 5)])

    assert (change.evidence is not None) is matches


@pytest.mark.parametrize("path", ["~/.zshrc", "$HOME/.zshrc", "{home}/.zshrc"])
def test_file_is_linked_to_its_command(home: Path, path: str) -> None:
    action = f"echo x >> {path.format(home=home)}"
    after = Snapshot(200, {"files": {"~/.zshrc": {"sha256": "x"}}})

    [change] = compare(Snapshot(100, {"files": {}}), after, [describe("", action, 5)])

    assert (change.evidence, change.mentioned_at) == ("echo", 5)


def test_npm_that_looks_into_another_folder_removes_nothing(home: Path) -> None:
    def npm(folder: str, **versions: str) -> Snapshot:
        items = {n: {"version": v, "path": f"{home}/{folder}/{n}"} for n, v in versions.items()}
        return Snapshot(100, {"npm": items})

    (home / "old/npm").mkdir(parents=True)
    (home / "old/eslint").mkdir()
    before = npm("old", npm="10", eslint="9", gone="1")

    changes = compare(before, npm("new", npm="11", serve="1"))

    assert [(change.name, change.kind) for change in changes] == [
        ("gone", "removed"),
        ("serve", "added"),
    ]
    assert [change.name for change in compare(before, npm("old", npm="11"))] == ["gone", "npm"]


def test_old_packages_in_another_npm_folder_are_not_new(home: Path) -> None:
    (home / "old").mkdir()
    time.sleep(0.05)  # File systems save less exact times than time.time().
    moment = time.time()
    time.sleep(0.05)
    (home / "new").mkdir()
    os.utime(home / "new", (0, 0))  # Installing may keep the time from the archive.
    (home / "linked").symlink_to(home / "old")
    names = ("old", "new", "linked", "unknown")
    items: dict[str, Item] = {n: {"version": "1", "path": str(home / n)} for n in names}

    changes = compare(Snapshot(moment, {"npm": {}}), Snapshot(moment + 1, {"npm": items}))

    assert [change.name for change in changes] == ["linked", "new", "unknown"]


def test_session_from_before_the_paths_were_saved_sees_no_changes() -> None:
    after = Snapshot(200, {"npm": {"eslint": {"version": "9", "path": "/x/eslint"}}})

    assert compare(packages(eslint="9"), after) == []


def test_package_manager_found_only_once_is_not_compared() -> None:
    before, after = Snapshot(100), packages(git="2")

    assert compare(before, after) == []
    assert "npm" in unreadable_sources(before, after)
    assert unreadable_sources(before, before) == {}


def test_files_in_a_folder_that_was_unreadable_are_not_new(home: Path, store: Store) -> None:
    app = home / ".config/app"
    app.mkdir(parents=True)
    (app / "conf").write_text("x")
    app.chmod(0)
    before = Snapshot(100, {"files": files.collect(store)})
    app.chmod(0o700)
    after = Snapshot(200, {"files": files.collect(store)})

    assert compare(before, after) == []
    assert "~/.config/app" in unreadable_sources(before, after)


def test_new_link_to_a_watched_folder_removes_nothing(home: Path, store: Store) -> None:
    (home / ".config/real/deep").mkdir(parents=True)
    (home / ".config/real/deep/f.txt").write_text("x")
    before = Snapshot(100, {"files": files.collect(store)})
    for name in ("a", "m", "z"):
        (home / ".config" / name).symlink_to(home / ".config/real/deep")
    after = Snapshot(200, {"files": files.collect(store)})

    assert {change.kind for change in compare(before, after)} == {"added"}


@pytest.mark.parametrize(
    "command", ["git worktree add ../fix", "claude --worktree fix", "rm -r .claude/worktrees/fix"]
)
def test_worktree_is_linked_to_its_command(command: str) -> None:
    after = Snapshot(200, {"worktrees": {"~/code/fix": {"branch": "x"}}})
    actions = [describe("", command, 5), describe("", "make fix", 6)]

    [change] = compare(Snapshot(100, {"worktrees": {}}), after, actions)

    assert change.mentioned_at == 5


def test_similar_name_is_no_evidence() -> None:
    [change] = compare(packages(), packages(eslint="9"), [describe("", "cat eslint.config.js", 5)])

    assert change.evidence is None


def test_new_link_to_a_known_folder_removes_nothing(home: Path, store: Store) -> None:
    (home / "shared/deep").mkdir(parents=True)
    (home / "shared/deep/f.txt").write_text("x")
    (home / ".config").mkdir()
    (home / ".config/m").symlink_to(home / "shared")
    before = Snapshot(100, {"files": files.collect(store)})
    for name in ("a", "b", "y", "z"):
        (home / ".config" / name).symlink_to(home / "shared")
        (home / ".config" / f"{name}-deep").symlink_to(home / "shared/deep")
    after = Snapshot(200, {"files": files.collect(store)})

    assert {change.kind for change in compare(before, after)} == {"added"}


def test_source_that_was_broken_only_before_is_reported() -> None:
    before, after = Snapshot(100, {}, {"npm": "broken"}), packages(a="1")

    assert unreadable_sources(before, after) == {"npm": "broken"}


def test_process_that_restarts_is_the_same_thing() -> None:
    first, second = (
        Change("processes", f"{pid}@1", "added", None, {"command": "node a.js", "ports": [80]})
        for pid in (1, 2)
    )

    assert first.key == second.key
