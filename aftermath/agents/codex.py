from aftermath.agents.agent import Agent

CODEX = Agent(
    id="codex",
    name="Codex",
    folder="~/.codex",
    folder_variable="CODEX_HOME",
    watched=("config.toml", "hooks.json", "AGENTS.md"),
    hooks_file="hooks.json",
    events={
        "SessionStart": None,
        # PostToolUse does not run for commands that fail or keep running, such as a server.
        "PreToolUse": "^(Bash|apply_patch|mcp__.*)$",
        "Stop": None,
    },
    # When a command changes, Codex asks the user to approve it again.
    id_in_command=False,
    after_install="Codex runs them only after you approve them: type /hooks in Codex.",
    after_remove="If you have other hooks in Codex, check them with /hooks.",
)
