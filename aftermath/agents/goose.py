# Documentation: https://goose-docs.ai/docs/guides/context-engineering/hooks

from functools import partial
from typing import Any

from aftermath.agents import json_hooks
from aftermath.agents.agent import Agent, Event
from aftermath.agents.agent import read_event as read_like_claude_code

# MCP tools are called <extension>__<tool>.
_TOOLS = "^(shell|write|edit|.+__.+)$"


def _read_event(payload: dict[str, Any]) -> Event | None:
    event = read_like_claude_code({**payload, "hook_event_name": payload["event"]})
    if event and "__" in event.tool:
        return event._replace(tool=f"mcp__{event.tool}")
    return event


GOOSE = Agent(
    id="goose",
    name="Goose",
    # Many agents share this folder.
    folder="~/.agents",
    own_folder="~/.config/goose",
    # Goose does not need a plugin.json next to the hooks.
    watched=("AGENTS.md", "plugins/aftermath/hooks/hooks.json"),
    hooks_file="plugins/aftermath/hooks/hooks.json",
    events={
        "SessionStart": None,
        "PostToolUse": _TOOLS,
        "PostToolUseFailure": _TOOLS,
        "Stop": None,
    },
    # The default of 30 seconds is short when a package manager is slow.
    add_hooks=partial(json_hooks.add, timeout=60),
    remove_hooks=json_hooks.remove_from_own_file,
    read_event=_read_event,
)
