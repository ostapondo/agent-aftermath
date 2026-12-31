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

from aftermath.secrets import redact
from aftermath.storage import SESSION_VARIABLE, Session, Store, nested_session

# The events we need, each with the tools it is limited to.
CLAUDE_EVENTS = {
    "SessionStart": None,
    "PostToolUse": "Bash|Edit|Write|mcp__.*",
    "PostToolUseFailure": "Bash|Edit|Write|mcp__.*",
    "Stop": None,
}
CODEX_EVENTS = {
    "SessionStart": None,
    # Codex does not run PostToolUse for commands that fail or keep running, such as a server.
    "PreToolUse": "Bash|apply_patch|mcp__.*",
    "Stop": None,
}

# Other tool input may be file content, which must not be stored.
_PATH_NAME = re.compile(r"(?:path|file|filename|directory|folder|source|destination)s?$", re.I)
_PATH = re.compile(r"(?:~|/|\.\.?/)[^\n]{0,1000}")
_PATCH = re.compile(r"\*\*\* Begin Patch.*?(?:\*\*\* End Patch|\Z)", re.DOTALL)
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
    action = " ".join(_commands_and_paths(event.get("tool_input")))
    if action and session.folder.exists():
        # A patch is mostly file content, which must not be stored, so only its paths are kept.
        action = _PATCH.sub(lambda patch: " ".join(_PATCHED_FILE.findall(patch[0])), action)
        session.log_action(redact(action))


def _commands_and_paths(value: Any, name: str = "") -> Iterator[str]:
    """Find what a tool was asked to do, at any depth, because every MCP tool has its own input."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from _commands_and_paths(inner, key)
    elif isinstance(value, list):
        for inner in value:
            yield from _commands_and_paths(inner, name)
    elif isinstance(value, str) and (
        name == "command" or (_PATH_NAME.search(name) and _PATH.fullmatch(value))
    ):
        yield value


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
    progress = session.load("progress")
    actions = len(session.actions())

    after = take_snapshot(store, session.id, before)
    session.save_snapshot("after", after)
    reported = set(progress["reported"]) if progress else set()
    changes = [c for c in leftovers(store, session, before, after).own if c.key not in reported]
    unreadable = {
        source: reason
        for source, reason in unreadable_sources(before, after).items()
        if source not in reported
    }
    if already_asked or not (changes or unreadable):
        session.save("progress", {"actions": actions, "reported": sorted(reported)})
        return None
    reported |= {change.key for change in changes} | unreadable.keys()
    session.save("progress", {"actions": actions, "reported": sorted(reported)})
    return report.for_agent(changes, unreadable)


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
