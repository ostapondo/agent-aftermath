"""Described in https://docs.github.com/en/copilot/reference/hooks-reference."""

import json
from typing import Any

from aftermath.agents import flat_hooks
from aftermath.agents.agent import Agent, Event, read_event

# Copilot may use its own names or those of Claude Code. Only MCP tools, <server>-<tool>, have "-".
_TOOLS = "bash|create|edit|str_replace_editor|apply_patch|Bash|Write|Edit|.+-.+"


def _read_event(payload: dict[str, Any]) -> Event | None:
    if payload["hook_event_name"] == "Stop" and "agent_id" in payload:
        return None  # A subagent that is sent back to work may never deliver its result.
    event = read_event(payload)
    if event is None:
        return None
    server, _, tool = event.tool.rpartition("-")
    return event._replace(
        tool=f"mcp__{server}__{tool}" if server else tool,
        tool_input=_arguments(event.tool_input),
    )


def _arguments(tool_input: Any) -> Any:
    """Copilot sends some arguments as text: JSON, or the patch itself."""
    if not isinstance(tool_input, str):
        return tool_input
    if tool_input.startswith("*** Begin Patch"):
        return {"command": tool_input.strip()}
    try:
        return json.loads(tool_input)
    except ValueError:
        return None


COPILOT_CLI = Agent(
    id="copilot-cli",
    name="GitHub Copilot CLI",
    folder="~/.copilot",
    folder_variable="COPILOT_HOME",
    watched=(
        "settings.json",
        "mcp-config.json",
        "copilot-instructions.md",
        "instructions",
        "hooks",
    ),
    hooks_file="hooks/aftermath.json",
    # Names in this style make Copilot send the same fields as Claude Code. PreToolUse is
    # avoided, because Copilot forbids the tool if that hook fails.
    events={
        "SessionStart": None,
        "PostToolUse": _TOOLS,
        "PostToolUseFailure": _TOOLS,
        "Stop": None,
    },
    add_hooks=flat_hooks.add,
    remove_hooks=flat_hooks.remove,
    read_event=_read_event,
)
