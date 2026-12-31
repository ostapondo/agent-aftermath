"""The terminal version of Grok Build. The desktop version is in cursor.py.

Described in https://docs.grok.com/build/features/hooks.md and, in more detail, in
https://github.com/xai-org/grok-build, crates/codegen/xai-grok-pager/docs/user-guide/10-hooks.md.
"""

from functools import partial
from typing import Any

from aftermath.agents import agent, json_hooks
from aftermath.agents.agent import Agent, Event

# Grok Build knows its own tools by these names too. MCP tools are called <server>__<tool>.
_TOOLS = "^(Bash|Edit|Write|.+__.+)$"


def read_event(payload: dict[str, Any]) -> Event | None:
    already_asked = payload.get("stopHookActive", False)
    event = agent.read_event({**payload, "stop_hook_active": already_asked})
    if event and "__" in event.tool:
        return event._replace(tool=f"mcp__{event.tool}")
    return event


GROK_BUILD = Agent(
    id="grok-build",
    name="Grok Build in the terminal",
    folder="~/.grok",
    folder_variable="GROK_HOME",
    watched=("config.toml", "AGENTS.md", "hooks"),
    hooks_file="hooks/aftermath.json",
    events={
        "SessionStart": None,
        "PostToolUse": _TOOLS,
        "PostToolUseFailure": _TOOLS,
        "Stop": None,
    },
    # Without a timeout, the first snapshot would be stopped after 5 seconds.
    add_hooks=partial(json_hooks.add, timeout=60),
    remove_hooks=json_hooks.remove_from_own_file,
    read_event=read_event,
    uses_hooks_of="claude-code",
    uses_them_if="hooks are not turned off under [compat.claude] in its config.toml",
    after_remove="If Grok Build has imported your Claude Code hooks, remove ours in "
    "~/.grok/hooks/imported-from-claude.json too.",
)
