"""The desktop app Cursor, since November 2026 Grok Build.

Described in https://cursor.com/docs/hooks.md.
"""

import json
import os
from typing import Any

from aftermath.agents import agent, flat_hooks
from aftermath.agents.agent import Agent, Event

_TOOLS = "^(Shell|Write|Delete|MCP:.+)$"


def read_event(payload: dict[str, Any]) -> Event | None:
    if "GROK_HOOK_EVENT" in os.environ:
        return None  # Grok Build in the terminal may read our file too, but has its own hooks.
    if payload.get("status", "completed") != "completed":
        return None  # The user interrupted the agent, so it must not go on.
    name = payload["hook_event_name"]
    event = agent.read_event(
        {
            **payload,
            "hook_event_name": name[0].upper() + name[1:],
            "session_id": payload["conversation_id"],
        }
    )
    return event and event._replace(tool=event.tool.replace("MCP:", "mcp__cursor__", 1))


def _ask(instructions: str) -> None:
    print(json.dumps({"followup_message": instructions}))


CURSOR = Agent(
    id="cursor",
    name="Cursor (Grok Build)",
    folder="~/.cursor",
    watched=("hooks.json", "mcp.json"),
    hooks_file="hooks.json",
    events={
        "sessionStart": None,
        "postToolUse": _TOOLS,
        "postToolUseFailure": _TOOLS,
        "stop": None,
    },
    add_hooks=flat_hooks.add,
    remove_hooks=flat_hooks.remove,
    read_event=read_event,
    ask=_ask,
    uses_hooks_of="claude-code",
    uses_them_if='"Include Third-Party Plugins, Skills, and Other Configs" is on in its settings',
)
