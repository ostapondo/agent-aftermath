"""What has to be known about a coding agent. By default, it works like Claude Code."""

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple

from aftermath.agents import json_hooks

Moment = Literal["start", "tool", "stop"]

_MOMENTS: dict[str, Moment] = {
    "SessionStart": "start",
    "PreToolUse": "tool",
    "PostToolUse": "tool",
    "PostToolUseFailure": "tool",
    "Stop": "stop",
}


class Event(NamedTuple):
    """A moment in a session, in the same form for every agent."""

    moment: Moment
    session_id: str
    # Named like in Claude Code, so mcp__<server>__<tool> for MCP.
    tool: str = ""
    tool_input: Any = None
    # The agent is still busy with our previous request.
    already_asked: bool = False
    # The session that started this one and answers for it, such as that of a subagent's parent.
    outer_session_id: str | None = None


def read_event(payload: dict[str, Any]) -> Event | None:
    moment = _MOMENTS.get(payload["hook_event_name"])
    return moment and Event(
        moment,
        payload["session_id"],
        payload.get("tool_name", ""),
        payload.get("tool_input"),
        payload.get("stop_hook_active", False),
    )


def ask(instructions: str) -> None:
    print(json.dumps({"decision": "block", "reason": instructions}))


@dataclass(frozen=True, kw_only=True)
class Agent:
    # Written into the hooks of users, so it must never change.
    id: str
    name: str

    # The settings folder, and the variable that moves it.
    folder: str
    folder_variable: str | None = None
    # Where the folder is if the variable names the one around it.
    folder_in_variable: str = ""
    # One of these shows that the agent is installed if other agents use the same folder.
    program: str | None = None
    own_folder: str | None = None
    # Files in this folder that are tracked like other settings.
    watched: tuple[str, ...]

    # Where in the folder the hooks are, and the events we need, each with its tools.
    hooks_file: str
    events: dict[str, str | None]
    # Pure functions from the old text of that file to the new one. Without a file the text is
    # empty, and a file that becomes empty is taken away.
    add_hooks: Callable[[str, dict[str, str | None], str], str] = json_hooks.add
    remove_hooks: Callable[[str], str] = json_hooks.remove

    # Understand what the agent sends to a hook, and send it back to work.
    read_event: Callable[[dict[str, Any]], Event | None] = read_event
    ask: Callable[[str], None] = ask
    # What the agent wants to hear after a tool if nothing should change.
    answer_to_tool: str = ""
    # Hooks without the id of the agent are understood like those of Claude Code.
    id_in_command: bool = True
    # The id of an agent earlier in AGENTS whose hooks this one runs too, so that it needs its own
    # only without them, and what must be true for that.
    uses_hooks_of: str | None = None
    uses_them_if: str = ""

    # What the user has to know or do.
    after_install: str = ""
    after_remove: str = ""

    def default_folder(self) -> Path:
        return Path(self.folder).expanduser()

    def current_folder(self) -> Path:
        default = _usual_folder(self.folder)
        custom = os.environ.get(self.folder_variable) if self.folder_variable else None
        # Without links in the path, undo can tell that it still leads to the same place.
        folder = Path(custom, self.folder_in_variable) if custom else default
        # Some agents expand "~" in the variable themselves.
        folder = folder.expanduser().resolve()
        return default if folder == default.resolve() else folder

    def hooks_path(self) -> Path:
        # resolve() keeps the link when the settings live in a dotfiles repository.
        return (self.current_folder() / self.hooks_file).resolve()

    def is_installed(self) -> bool:
        if self.program:
            return shutil.which(self.program) is not None
        if self.own_folder:
            return _usual_folder(self.own_folder).is_dir()
        return self.current_folder().is_dir()


def _usual_folder(name: str) -> Path:
    """Return a folder that starts with "~", or where XDG_CONFIG_HOME moves it to."""
    default = Path(name).expanduser()
    usual_parent = Path("~/.config").expanduser()
    parent = os.environ.get("XDG_CONFIG_HOME")
    if not parent or not default.is_relative_to(usual_parent):
        return default
    moved = Path(parent, default.relative_to(usual_parent)).resolve()
    return default if moved == default.resolve() else moved
