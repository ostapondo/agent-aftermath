from typing import Any

from aftermath.agents import agent
from aftermath.agents.agent import Agent, Event

_EVENTS = {"AfterTool": "PostToolUse", "AfterAgent": "Stop"}


def _read_event(payload: dict[str, Any]) -> Event | None:
    event = payload["hook_event_name"]
    payload = {**payload, "hook_event_name": _EVENTS.get(event, event)}
    # The name is mcp_<server>_<tool>, which does not tell where the server ends.
    if mcp := payload.get("mcp_context"):
        payload["tool_name"] = f"mcp__{mcp['server_name']}__{mcp['tool_name']}"
    return agent.read_event(payload)


GEMINI_CLI = Agent(
    id="gemini-cli",
    name="Gemini CLI",
    folder="~/.gemini",
    folder_variable="GEMINI_CLI_HOME",
    folder_in_variable=".gemini",
    # Antigravity has the same folder.
    program="gemini",
    watched=("settings.json", "GEMINI.md"),
    hooks_file="settings.json",
    events={
        "SessionStart": None,
        # This also runs for commands that fail or go on in the background.
        "AfterTool": "^(run_shell_command|write_file|replace|mcp_.*)$",
        "AfterAgent": None,
    },
    read_event=_read_event,
    after_install="Gemini CLI runs them only in folders that you trust: type /permissions there.",
)
