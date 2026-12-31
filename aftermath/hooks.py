"""Make an agent check itself: the agent runs this module at key moments of a session.

It starts after every command of the agent, so slow imports are avoided here.
"""

import json
import os
import re
import shlex
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from aftermath.agents import AGENTS
from aftermath.agents.agent import Event
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.models import Change
from aftermath.secrets import redact
from aftermath.storage import SESSION_VARIABLE, Session, Store, nested_session

# Reading a file is no evidence of changing it. In names with single underscores, it is not clear
# where the server ends, so a tool such as mcp_x_mark_read also counts as reading.
_READING_TOOL = re.compile(r"(?:mcp__.*__|mcp_(?!_).*_)(?:read|get|list|search(?!.*[Rr]eplace))")
# Other tool input may be file content, which must not be stored.
_PATH_NAME = re.compile(r"(?:path|file|filename|directory|folder|source|destination)s?$", re.I)
_PATH = re.compile(r"(?:~/|/(?!/))[^\n]{1,1000}")
# An added line may also contain the end marker, but never at its start.
_PATCH = re.compile(r"\*\*\* Begin Patch.*?(?:^\*\*\* End Patch|\Z)", re.DOTALL | re.MULTILINE)
_PATCHED_FILE = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", re.MULTILINE)


def on_session_start(session: Session, store: Store, outer_id: str | None = None) -> None:
    from aftermath.collectors import take_snapshot

    names = nested_session(session.id).split("/")
    if outer_id:
        outer_names = store.session(outer_id).load("nested") or [outer_id]
        names = list(dict.fromkeys([*outer_names, *names]))
    if environment_file := os.environ.get("CLAUDE_ENV_FILE"):
        with Path(environment_file).open("a") as file:
            file.write(f"export {SESSION_VARIABLE}={shlex.quote('/'.join(names))}\n")
    session.save("nested", names)
    # A resumed session keeps its original starting point.
    if session.snapshot("before") is None:
        session.save_snapshot("before", take_snapshot(store, session.id))


def on_tool_use(session: Session, event: Event) -> None:
    if _READING_TOOL.match(event.tool):
        return
    # A patch is mostly file content, which must not be stored, so only its paths are kept.
    action = " ".join(
        redact(_PATCH.sub(lambda patch: " ".join(_PATCHED_FILE.findall(patch[0])), text))
        for text in _commands_and_paths(event.tool_input)
    )
    if action and session.folder.exists():
        session.log_action(action)


def _commands_and_paths(value: Any, name: str = "") -> Iterator[str]:
    """Find what a tool was asked to do, at any depth, because every MCP tool has its own input."""
    if name == "command" and isinstance(value, str | list):
        words = [value] if isinstance(value, str) else value
        yield " ".join(word for word in words if isinstance(word, str))
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield from _commands_and_paths(inner, key)
    elif isinstance(value, list):
        for inner in value:
            yield from _commands_and_paths(inner, name)
    elif isinstance(value, str) and _PATH_NAME.search(name) and _is_path(value):
        yield value


def _is_path(value: str) -> bool:
    """Tell a path from file content that only starts like one, such as a comment."""
    try:
        folder = Path(value).expanduser().parent
        return bool(_PATH.fullmatch(value)) and folder != Path("/") and folder.is_dir()
    except (OSError, ValueError, RuntimeError):
        return False


def on_stop(session: Session, store: Store, *, already_asked: bool) -> str | None:
    """Return cleanup instructions if the agent left something new behind.

    Every finding is reported once, so the agent cannot get stuck in a loop.
    """
    from aftermath import report
    from aftermath.collectors import take_snapshot
    from aftermath.compare import unreadable_sources
    from aftermath.leftovers import leftovers

    before = session.snapshot("before")
    if before is None:
        return None
    progress = session.load("progress") or {}
    last_check = session.snapshot("after") or before
    after = take_snapshot(store, session.id, before)
    new_actions = store.actions_inside(session, since=last_check.created_at)
    if new_actions or not progress:
        # Later changes may be the user's own, and undo must not take them back.
        session.save_snapshot("after", after)

    found = leftovers(store, session, before, after)
    still_there = {change.key for change in (*found.own, *found.possibly_others)}
    asked = {
        key: digest if key in still_there or key.split(":")[0] not in after.sources else "gone"
        for key, digest in progress.get("asked", {}).items()
    }

    def is_news(change: Change) -> bool:
        if change.key not in asked:
            return True
        # Apps rewrite their settings and lock files all the time, so a change is not enough.
        return change.digest != asked[change.key] and change.evidence in new_actions

    changes = [change for change in found.own if is_news(change)]
    asked_unreadable = progress.get("unreadable", [])
    unreadable = {
        source: reason
        for source, reason in unreadable_sources(before, after).items()
        if source not in asked_unreadable
    }
    instructions = None
    if not already_asked and (changes or unreadable):
        asked |= {change.key: change.digest for change in changes}
        asked_unreadable += unreadable
        instructions = report.for_agent(changes, unreadable)
    if already_asked:
        # Nothing may be said now, so what came back waits for the next time.
        returned = {change.key for change in changes if asked.get(change.key) == "gone"}
        asked = {key: digest for key, digest in asked.items() if key not in returned}
    session.save("progress", {"asked": asked, "unreadable": asked_unreadable})
    return instructions


def main() -> None:
    agent = AGENTS[sys.argv[1]] if len(sys.argv) > 1 else CLAUDE_CODE
    event = agent.read_event(json.load(sys.stdin))
    if event is None:
        return
    store = Store()
    session = store.session(event.session_id)
    match event.moment:
        case "start":
            on_session_start(session, store, event.outer_session_id)
        case "tool":
            on_tool_use(session, event)
            print(agent.answer_to_tool, end="")
        case "stop":
            instructions = on_stop(session, store, already_asked=event.already_asked)
            if instructions:
                agent.ask(instructions)


if __name__ == "__main__":
    main()
