# Documentation: https://antigravity.google/docs/hooks?tab=cli

import json
from typing import Any

from aftermath.agents.agent import Agent, Event
from aftermath.agents.json_hooks import dump, parse

# One entry of the hooks file, next to those of the user.
_ENTRY = "aftermath"
# With any other reason, such as USER_CANCELED or MAX_INVOCATIONS, the agent was stopped.
_FINISHED = ("NO_TOOL_CALL", "TERMINAL_STEP_TYPE")


def _add(text: str, events: dict[str, str | None], command: str) -> str:
    # The default of 30 seconds is short when a package manager is slow.
    handler = {"type": "command", "command": command, "timeout": 60}
    ours = {
        event: [{"matcher": tools, "hooks": [handler]}] if tools else [handler]
        for event, tools in events.items()
    }
    return dump({**parse(text), _ENTRY: ours})


def _remove(text: str) -> str:
    settings = parse(text)
    if _ENTRY not in settings:
        return text
    del settings[_ENTRY]
    return dump(settings)


def _read_event(payload: dict[str, Any]) -> Event | None:
    conversation = payload["conversationId"]
    # A subagent has its own conversation, but its work belongs to the agent that started it.
    session_id = payload.get("rootConversationId") or conversation
    match payload["hookEventName"]:
        case "SessionStart":
            return Event("start", session_id)
        case "PostToolUse":
            return Event("tool", session_id, *_tool(payload["toolCall"]))
        case "Stop" if session_id == conversation:
            asked = payload.get("continuationActive", False)
            stopped = payload.get("terminationReason") not in _FINISHED
            return Event("stop", session_id, already_asked=asked or stopped)
    return None


def _tool(call: dict[str, Any]) -> tuple[str, Any]:
    arguments = call.get("args") or {}
    match call["name"]:
        case "run_command":
            return "run_command", {"command": arguments.get("CommandLine")}
        case "call_mcp_tool":
            name = f"mcp__{arguments.get('ServerName')}__{arguments.get('ToolName')}"
            return name, arguments.get("Arguments")
        case name:
            return name, arguments


def _ask(instructions: str) -> None:
    print(json.dumps({"decision": "continue", "reason": instructions}))


ANTIGRAVITY_CLI = Agent(
    id="antigravity-cli",
    name="Antigravity CLI",
    # Gemini CLI has the same folder.
    folder="~/.gemini",
    program="agy",
    # Not antigravity-cli/settings.json: Antigravity rewrites it at every start.
    watched=(
        "GEMINI.md",
        "AGENTS.md",
        "config/GEMINI.md",
        "config/AGENTS.md",
        "config/hooks.json",
        "config/mcp_config.json",
    ),
    hooks_file="config/hooks.json",
    events={
        "SessionStart": None,
        # It also runs after failed tools. Some versions deny a tool when PreToolUse is silent.
        "PostToolUse": "^(run_command|write_file|edit_file|call_mcp_tool|mcp_.*)$",
        "Stop": None,
    },
    add_hooks=_add,
    remove_hooks=_remove,
    read_event=_read_event,
    ask=_ask,
    answer_to_tool="{}",
)
