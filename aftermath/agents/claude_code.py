from functools import partial
from typing import Any

from aftermath.agents import agent, cursor, json_hooks
from aftermath.agents.agent import Agent, Event

# Cursor runs these hooks too, and some of its tools have other names.
_TOOLS = "^(Bash|Edit|Write|Shell|Delete|mcp__.*|MCP:.+)$"


def _read_event(payload: dict[str, Any]) -> Event | None:
    """Recognize the agents that run these hooks too. Codex has the same command and format."""
    if "cursor_version" in payload:
        return cursor.read_event(payload)
    return agent.read_event(payload)


CLAUDE_CODE = Agent(
    id="claude-code",
    name="Claude Code",
    folder="~/.claude",
    watched=("settings.json", "CLAUDE.md"),
    hooks_file="settings.json",
    events={
        "SessionStart": None,
        "PostToolUse": _TOOLS,
        "PostToolUseFailure": _TOOLS,
        "Stop": None,
    },
    # The default of Claude Code, written down for other agents that use these hooks.
    add_hooks=partial(json_hooks.add, timeout=600),
    read_event=_read_event,
    id_in_command=False,
)
