"""Make an agent check itself: Claude Code or Codex runs this module at key moments of a session.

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

from aftermath.models import Change
from aftermath.secrets import redact
from aftermath.storage import SESSION_VARIABLE, Session, Store, nested_session

# The events we need, each with the tools it is limited to.
CLAUDE_EVENTS = {
    "SessionStart": None,
    "PostToolUse": "^(Bash|Edit|Write|mcp__.*)$",
    "PostToolUseFailure": "^(Bash|Edit|Write|mcp__.*)$",
    "Stop": None,
}
CODEX_EVENTS = {
    "SessionStart": None,
    # Codex does not run PostToolUse for commands that fail or keep running, such as a server.
    "PreToolUse": "^(Bash|apply_patch|mcp__.*)$",
    "Stop": None,
}

# Reading a file is no evidence of changing it.
_READING_TOOL = re.compile(r"mcp__.*__(?:read|get|list|search(?!.*[Rr]eplace))")
# Other tool input may be file content, which must not be stored.
_PATH_NAME = re.compile(r"(?:path|file|filename|directory|folder|source|destination)s?$", re.I)
_PATH = re.compile(r"(?:~/|/(?!/))[^\n]{1,1000}")
# An added line may also contain the end marker, but never at its start.
_PATCH = re.compile(r"\*\*\* Begin Patch.*?(?:^\*\*\* End Patch|\Z)", re.DOTALL | re.MULTILINE)
_PATCHED_FILE = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", re.MULTILINE)


def on_session_start(session: Session, store: Store) -> None:
    from aftermath.collectors import take_snapshot

    if environment_file := os.environ.get("CLAUDE_ENV_FILE"):
        with Path(environment_file).open("a") as file:
            file.write(f"export {SESSION_VARIABLE}={shlex.quote(nested_session(session.id))}\n")
    session.save("nested", nested_session(session.id).split("/"))
    # A resumed session keeps its original starting point.
    if session.snapshot("before") is None:
        session.save_snapshot("before", take_snapshot(store, session.id))


def on_tool_use(session: Session, event: dict[str, Any]) -> None:
    if _READING_TOOL.match(event.get("tool_name", "")):
        return
    # A patch is mostly file content, which must not be stored, so only its paths are kept.
    action = " ".join(
        redact(_PATCH.sub(lambda patch: " ".join(_PATCHED_FILE.findall(patch[0])), text))
        for text in _commands_and_paths(event.get("tool_input"))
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
    actions = session.actions()
    new_actions = actions[progress.get("actions", 0) :]
    after = take_snapshot(store, session.id, before)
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
    session.save(
        "progress", {"actions": len(actions), "asked": asked, "unreadable": asked_unreadable}
    )
    return instructions


def main() -> None:
    event = json.load(sys.stdin)
    store = Store()
    session = store.session(event["session_id"])
    match event["hook_event_name"]:
        case "SessionStart":
            on_session_start(session, store)
        case "PreToolUse" | "PostToolUse" | "PostToolUseFailure":
            on_tool_use(session, event)
        case "Stop":
            instructions = on_stop(
                session, store, already_asked=event.get("stop_hook_active", False)
            )
            if instructions:
                print(json.dumps({"decision": "block", "reason": instructions}))


if __name__ == "__main__":
    main()
