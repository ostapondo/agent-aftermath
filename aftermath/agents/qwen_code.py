from aftermath.agents.agent import Agent

# Commands also run in "monitor", which watches them while the agent goes on.
_TOOLS = "^(run_shell_command|monitor|write_file|edit|notebook_edit|mcp__.*)$"

QWEN_CODE = Agent(
    id="qwen-code",
    name="Qwen Code",
    folder="~/.qwen",
    folder_variable="QWEN_HOME",
    watched=("settings.json", "QWEN.md", "AGENTS.md"),
    hooks_file="settings.json",
    events={
        "SessionStart": None,
        "PostToolUse": _TOOLS,
        "PostToolUseFailure": _TOOLS,
        "Stop": None,
    },
)
