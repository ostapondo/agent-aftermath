"""Find what changed between two snapshots and what probably caused it."""

from collections.abc import Sequence
from pathlib import Path

from aftermath.actions import Action
from aftermath.models import Change, Item, Kind, Snapshot

# Linux knows the boot time only in whole seconds, so a process may seem to start too early.
_START_TIME_ERROR = 1.1
# "git worktree add", "claude --worktree" and usual folders
_WORKTREE_WORDS = ("worktree", "--worktree", "worktrees", ".worktrees")


def compare(before: Snapshot, after: Snapshot, actions: Sequence[Action] = ()) -> list[Change]:
    """Return the changes in every source that both snapshots could read."""
    changes = []
    for source in before.sources.keys() & after.sources.keys():
        old_items, new_items = before.sources[source], after.sources[source]
        unreadable = _unreadable(old_items) | _unreadable(new_items)
        for name in old_items.keys() | new_items.keys():
            if any(name == path or name.startswith(f"{path}/") for path in unreadable):
                continue
            old, new = old_items.get(name), new_items.get(name)
            if "vendor" in Path(name).parts and before.known_sources != after.known_sources:
                continue  # Version 0.0.1 has listed these folders.
            kind = _kind(old, new)
            if kind is None:
                continue
            if _is_elsewhere(old, new):
                continue
            if old is None and _was_installed_before(new, before.created_at):
                continue
            if source == "processes" and not _started_after(new, before.created_at):
                continue
            found = _last_mention(source, name, actions)
            evidence = (found.label, found.moment) if found else ()
            changes.append(Change(source, name, kind, old, new, *evidence))
    return sorted(changes, key=lambda change: (change.source, change.name))


def unreadable_sources(before: Snapshot, after: Snapshot) -> dict[str, str]:
    """Return what could not be compared, with the reason."""
    found_once = before.sources.keys() ^ after.sources.keys()
    reasons = dict.fromkeys(sorted(found_once), "its program was available only once")
    for source in before.sources.keys() & after.sources.keys():
        old, new = _unreadable(before.sources[source]), _unreadable(after.sources[source])
        # A file that is never readable is not news, and nobody can act on it.
        reasons |= dict.fromkeys(sorted(old ^ new), "it was readable only once")
        # But in a folder with too many files, there is a lot that nobody has looked at.
        reasons |= {n: i["unreadable"] for n, i in after.sources[source].items() if "too_many" in i}
    return {**reasons, **before.unavailable, **after.unavailable}


def _unreadable(items: dict[str, Item]) -> set[str]:
    return {name for name, item in items.items() if "unreadable" in item}


def is_same(old: Item | None, new: Item | None) -> bool:
    """Tell whether two items are in the same state, whatever is known about their content."""
    if old is None or new is None:
        return old is new
    # Another version of aftermath may have another opinion on what looks secret.
    opinions = {"secret", "backup"}
    ignored = {*opinions, "path"}  # Version 0.0.1 did not save the path.
    return {k: v for k, v in old.items() if k not in ignored} == {
        k: v for k, v in new.items() if k not in ignored
    }


def _kind(old: Item | None, new: Item | None) -> Kind | None:
    if is_same(old, new):
        return None
    if old is None:
        return "added"
    return "removed" if new is None else "changed"


def _is_elsewhere(old: Item | None, new: Item | None) -> bool:
    """Tell whether npm only looks into another folder now, for example of another Node version."""
    if old is None or "path" not in old or (new and new.get("path") == old["path"]):
        return False
    return Path(old["path"]).exists()


def _was_installed_before(package: Item | None, moment: float) -> bool:
    """Tell whether a package only seems new, because npm looked into another folder before."""
    if package is None or "path" not in package:
        return False
    try:
        # Unlike st_mtime, no program can set this time to an older one. Of a linked package, the
        # link counts and not the project that it leads to.
        return Path(package["path"]).lstat().st_ctime < moment
    except OSError:
        return False


def _started_after(process: Item | None, moment: float) -> bool:
    """Tell whether a process is new, and not an older one that only now opened a port."""
    return process is not None and process["started_at"] > moment - _START_TIME_ERROR


def _last_mention(source: str, name: str, actions: Sequence[Action]) -> Action | None:
    if source == "processes":
        return None  # A process proves its origin with the session variable instead.
    if source == "worktrees":
        # Commands usually name a worktree by a relative path, such as ../fix.
        name = Path(name).name
        actions = [action for action in actions if any(map(action.mentions, _WORKTREE_WORDS))]
    if source == "pip":
        name = name.partition(" ")[0]  # Without the folder it is in.
    is_pip = source == "pip"
    return next((a for a in reversed(actions) if a.mentions(name, is_pip=is_pip)), None)
