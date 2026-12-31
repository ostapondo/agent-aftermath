"""Put files back the way they were before the session.

Only files are undone here. The rest gets a ready-made command instead,
because removing them cannot be reversed.
"""

import shlex
import shutil
import time
from pathlib import Path

from aftermath.collectors import files, python_packages
from aftermath.collectors.packages import MANAGERS
from aftermath.compare import is_same
from aftermath.models import Change
from aftermath.storage import Session, Store, write_atomic


class UndoError(Exception):
    pass


def is_file(change: Change) -> bool:
    return change.source in ("files", "autostart") and change.name != "crontab"


def is_restored(change: Change) -> bool:
    return change.before is not None and is_same(files.describe(_path(change)), change.before)


def obstacle(change: Change) -> str | None:
    """Return why this file cannot be undone safely, or None if it can."""
    path = _path(change)
    current = files.describe(path)
    if current is None and change.before is None:
        return "it is already gone"
    if not is_same(current, change.after):
        return "it changed again after the session"
    folder = path.parent
    if folder.is_relative_to(Path.home()):
        folder = Path.home().resolve() / folder.relative_to(Path.home())
    if path.parent.resolve() != folder:
        return "it is behind a folder link, which may lead somewhere else now"
    if change.before is None:
        return None
    if path.is_dir():
        return "a folder is in its place"
    if "sha256" not in change.before:
        return "it was a link without a file behind it"
    if not change.before.get("backup"):
        return "it looks secret" if change.before.get("secret") else "it is too large"
    if change.before["link"] != (change.after or {}).get("link"):
        return "it was replaced with, or used to be, a symbolic link"
    return None


def undo(change: Change, store: Store, session: Session) -> None:
    """Undo one file change, keeping the current version in the session's trash."""
    # The user may have edited the file while the confirmation question was open.
    if reason := obstacle(change):
        raise UndoError(reason)
    path = _path(change)
    trash = (
        session.folder / "trash" / str(time.time_ns()) / change.name.removeprefix("~").lstrip("/")
    )
    content = store.backup(change.before["sha256"]) if change.before else b""
    trash.parent.mkdir(parents=True, mode=0o700)
    if change.before is None:
        shutil.move(path, trash)
    else:
        if path.exists():  # The target of a link may be missing.
            shutil.copy2(path, trash)
        # resolve() keeps a symbolic link in place and writes to the file it points to.
        write_atomic(path.resolve(), content, change.before["mode"])
    forget(change, session)


def command_for(change: Change) -> str | None:
    """Return a command that undoes a change which is not a file, if there is one."""
    if change.source == "processes" and change.after and change.after["from_agent"]:
        return f"kill {change.after['pid']}"
    if change.source == "autostart" and change.name == "crontab":
        return "crontab -e"
    if change.source == "worktrees" and change.kind == "added":
        return f"git worktree remove {shlex.quote(change.name)}"
    if change.source == "docker" and change.kind == "added":
        return f"docker stop {change.name} && docker rm {change.name}"
    if change.source == "docker volumes" and change.kind == "added":
        return f"docker volume rm {change.name}  # deletes the data in it"
    if change.source == "pip" and change.after and change.kind == "added":
        return python_packages.uninstall_command(change.name, change.after)
    manager = MANAGERS.get(change.source)
    return f"{manager.uninstall} {change.name}" if manager and change.kind == "added" else None


def _path(change: Change) -> Path:
    return Path(change.name).expanduser()


def forget(change: Change, session: Session) -> None:
    """Update the saved end state, so that later reports no longer show this change."""
    after = session.snapshot("after")
    if after is None or change.source not in after.sources:
        return
    items = after.sources[change.source]
    if change.before is None:
        # The files behind a link disappear together with it.
        for name in [n for n in items if n == change.name or n.startswith(f"{change.name}/")]:
            del items[name]
    else:
        items[change.name] = change.before
    session.save_snapshot("after", after)
