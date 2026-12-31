"""Describe changes, for a person or for an agent."""

import difflib
import re

from rich.console import Console, Group
from rich.table import Table
from rich.text import Text

from aftermath.models import Change, Item
from aftermath.storage import Store

_SIGNS = {"added": ("+", "green"), "changed": ("~", "yellow"), "removed": ("-", "red")}


def show(console: Console, changes: list[Change], unreadable: dict[str, str]) -> None:
    if not changes and not unreadable:
        console.print("Nothing changed outside the project.", style="green")
    for source in dict.fromkeys(change.source for change in changes):
        table = Table.grid(padding=(0, 2))
        table.add_column()
        table.add_column(overflow="fold")  # Never cut a name: it is needed to find the thing.
        table.add_column()
        for change in (change for change in changes if change.source == source):
            sign, color = _SIGNS[change.kind]
            table.add_row(Text(f"  {sign}", color), _title(change), Text(cause(change), "dim"))
        console.print(Group(Text(source, "bold"), table))
    for source, reason in unreadable.items():
        console.print(Text(f"Could not check {source}: {reason}", "yellow"))


def for_agent(
    changes: list[Change], unreadable: dict[str, str], possibly_others: list[Change] | None = None
) -> str:
    unclear = [change for change in changes if _is_unclear(change)]
    lines = []
    if len(changes) > len(unclear):
        lines.append("These things changed outside the project since the session started:")
        lines += [_line(change) for change in changes if change not in unclear]
        lines += [
            "Clean up what you left behind by accident. For what the user asked for, tell the user",
            "that it stays and why. Do not touch anything that you did not create or change.",
        ]
    if unclear:
        lines.append("It is not known who started these. Stop only what you started yourself:")
        lines += [f"- {_title(change)}" for change in unclear]
    if possibly_others:
        lines.append("Another agent probably changed these. Leave them alone if it was not you:")
        lines += [_line(change) for change in possibly_others]
    if unreadable:
        lines.append("These sources could not be checked, so tell the user about them:")
        lines += [f"- {source}: {reason}" for source, reason in unreadable.items()]
    return "\n".join(lines) or "Clean: nothing was left behind."


def patch(change: Change, store: Store) -> str:
    """Return a unified diff of a text file, or an empty string if there is no backup."""
    old, new = _content(change.before, store), _content(change.after, store)
    if old is None or new is None:
        return ""
    name = printable(change.name)
    if old != new and old.splitlines() == new.splitlines():
        return f"{name}: only the ends of lines changed"
    lines = difflib.unified_diff(
        old.splitlines(), new.splitlines(), f"before {name}", f"after {name}", lineterm=""
    )
    return "\n".join(map(printable, lines))


def printable(text: str) -> str:
    """Show control characters as text, because they could rewrite what is on the screen."""
    return re.sub(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]", lambda found: ascii(found[0])[1:-1], text)


def _line(change: Change) -> str:
    reason = f" ({cause(change)})" if cause(change) else ""
    return f"- {change.source}: {change.kind} {_title(change)}{reason}"


def _is_unclear(change: Change) -> bool:
    """Tell whether this is a new process without the mark of an agent."""
    return change.source == "processes" and not (change.after or {}).get("from_agent")


def cause(change: Change) -> str:
    if _is_unclear(change):
        return "not known who started it"
    if change.after and change.after.get("from_agent"):
        return "started by the agent"
    return f"mentioned in: {_shorten(change.evidence)}" if change.evidence else ""


def _title(change: Change) -> Text:
    return Text(printable(_describe(change)))


def _describe(change: Change) -> str:
    old, new = change.before or {}, change.after or {}
    if change.source == "processes":
        ports = "".join(f" :{port}" for port in new["ports"])
        return f"{_command(new['command'])}{ports} (pid {new['pid']})"
    if "version" in {**old, **new}:
        versions = " -> ".join(item["version"] for item in (old, new) if item)
        return f"{change.name} {versions}"
    if change.source == "docker":
        item = new or old
        ports = f", ports {item['ports']}" if item["ports"] else ""
        return f"{change.name} [{item['image']}] {item['state']}{ports}"
    if change.source == "worktrees":
        item = new or old
        warning = ", has uncommitted changes" if item["uncommitted"] else ""
        return f"{change.name} [{item['branch'] or 'no branch'}]{warning}"
    return change.name


def _command(command: str) -> str:
    """Shorten a command and drop the folder of its program, which hides the useful part."""
    program, _, arguments = command.partition(" ")
    return _shorten(f"{program.rsplit('/', 1)[-1]} {arguments}")


def _shorten(text: str, limit: int = 70) -> str:
    line = printable(" ".join(text.split()))
    return line if len(line) <= limit else f"{line[: limit - 1]}…"


def _content(item: Item | None, store: Store) -> str | None:
    if item is None:
        return ""
    if not item.get("backup"):
        return None
    try:
        return store.backup(item["sha256"]).decode("utf-8", errors="replace")
    except OSError:
        return None  # Somebody cleaned up the store, or the copy is damaged.
