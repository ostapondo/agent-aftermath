from typing import Any

from aftermath.agents import agent
from aftermath.agents.agent import Agent, Event


def _read_event(payload: dict[str, Any]) -> Event | None:
    payload = dict(payload)
    tool = payload.get("tool_name", "")
    if "___" in tool:
        payload["tool_name"] = "mcp__" + tool.replace("___", "__", 1)
    if tool == "ApplyPatch":
        # The first line marks the rest as a patch, of which only the paths are kept.
        payload["tool_input"] = {
            "command": f"*** Begin Patch\n{payload['tool_input'].get('input')}"
        }
    event = agent.read_event(payload)
    # A subagent has a session of its own, but only its parent answers to the user.
    return event and event._replace(outer_session_id=payload.get("calling_session_id"))


FACTORY_DROID = Agent(
    id="factory-droid",
    name="Factory Droid",
    folder="~/.factory",
    watched=("settings.json", "settings.local.json", "hooks.json", "mcp.json", "AGENTS.md"),
    # An event in hooks.json switches off the same event in settings.json, but not in this file.
    hooks_file="settings.local.json",
    events={
        "SessionStart": None,
        # PostToolUse does not run for commands that fail. MCP tools are named <server>___<tool>.
        "PreToolUse": "^(Execute|Create|Edit|ApplyPatch|.+___.+)$",
        "Stop": None,
    },
    read_event=_read_event,
)
