"""Described in https://docs.devin.ai/cli/extensibility/hooks/overview.md."""

from functools import partial

from aftermath.agents import json_hooks
from aftermath.agents.agent import Agent

DEVIN_CLI = Agent(
    id="devin-cli",
    name="Devin CLI",
    folder="~/.config/devin",
    watched=("config.json",),
    hooks_file="config.json",
    events={
        "SessionStart": None,
        # This event also runs for tools that failed.
        "PostToolUse": "^(exec|write|edit|apply_patch|notebook_edit|mcp_call_tool|mcp__.*)$",
        "Stop": None,
    },
    # How long Devin waits by default is not documented.
    add_hooks=partial(json_hooks.add, timeout=60),
    uses_hooks_of="claude-code",
    uses_them_if="read_config_from.claude is not false in its config.json",
)
