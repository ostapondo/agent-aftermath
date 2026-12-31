from aftermath.agents.agent import Agent

_TOOLS = "^(Bash|Edit|Write|mcp__.*)$"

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
    id_in_command=False,
)
