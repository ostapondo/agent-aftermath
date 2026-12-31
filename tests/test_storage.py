import os
from pathlib import Path

import pytest

from aftermath.storage import Store, nested_session, write_atomic


@pytest.mark.parametrize("bad_id", ["../x", "", "a/b", ".hidden"])
def test_session_id_cannot_leave_the_store(store: Store, bad_id: str) -> None:
    with pytest.raises(ValueError, match="invalid session id"):
        store.session(bad_id)


def test_nested_session_belongs_to_the_outer_one(monkeypatch: pytest.MonkeyPatch) -> None:
    assert nested_session("inner") == "inner"

    monkeypatch.setenv("AFTERMATH_SESSION", "outer")

    assert nested_session("inner") == "outer/inner"

    monkeypatch.setenv("AFTERMATH_SESSION", "outer/inner")

    assert nested_session("inner") == "outer/inner"


def test_half_written_action_does_not_hide_the_others(store: Store) -> None:
    session = store.session("x")
    session.save("before", {})
    session.log_action("one", "x")
    with (session.folder / "actions.jsonl").open("a") as file:
        file.write('[1, "tw\n')
    session.log_action("three", "x")

    assert [action.label for action in session.actions()] == ["one", "three"]


def test_failed_write_leaves_nothing_behind(home: Path) -> None:
    (home / "target").mkdir()

    with pytest.raises(OSError, match="target"):
        write_atomic(home / "target", b"x")

    assert not list(home.glob(".aftermath-*"))


def test_newest_session_comes_first(store: Store) -> None:
    for name, moment in (("b", 100), ("c", 300), ("a", 200)):
        store.session(name).save("before", {})
        os.utime(store.session(name).folder / "before.json", (moment, moment))

    assert [session.id for session in store.sessions()] == ["c", "a", "b"]


def test_damaged_backup_is_never_restored_and_gets_repaired(store: Store) -> None:
    digest = store.add_backup(b"alias a=b")
    (store.root / "backups" / digest).write_bytes(b"")

    with pytest.raises(OSError, match="damaged"):
        store.backup(digest)

    store.add_backup(b"alias a=b")
    assert store.backup(digest) == b"alias a=b"
