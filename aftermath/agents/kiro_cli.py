# Documentation: https://kiro.dev/docs/hooks/types

from typing import Any

from aftermath.agents.agent import Agent
from aftermath.agents.json_hooks import dump, is_ours, parse

# Kiro takes the exit code of a hook that fails for a request to go on, or to block the tool. This
# also counts when Python is gone.
_FAIL_QUIETLY = " 2>/dev/null || exit 0"


def _add(text: str, events: dict[str, str | None], command: str) -> str:
    settings = parse(text)
    ours = [
        {
            "name": f"aftermath {event}",
            "trigger": event,
            **({"matcher": tools} if tools else {}),
            "action": {"type": "command", "command": command + _FAIL_QUIETLY},
        }
        for event, tools in events.items()
    ]
    return dump({"version": "v1", **settings, "hooks": _others(settings) + ours})


def _remove(text: str) -> str:
    settings = parse(text)
    others = _others(settings)
    if others == settings.get("hooks", []):
        return text
    # The file is ours, so it is taken away unless the user has added something.
    return dump({**settings, "hooks": others}) if others else ""


def _others(settings: dict[str, Any]) -> list[dict[str, Any]]:
    # Hooks with a prompt have no command.
    hooks = settings.get("hooks", [])
    commands = [hook["action"].get("command", "").removesuffix(_FAIL_QUIETLY) for hook in hooks]
    return [hook for hook, command in zip(hooks, commands, strict=True) if not is_ours(command)]


KIRO_CLI = Agent(
    id="kiro-cli",
    name="Kiro CLI",
    folder="~/.kiro",
    folder_variable="KIRO_HOME",
    # Kiro IDE has the same folder.
    program="kiro-cli",
    watched=("hooks", "steering", "settings/mcp.json"),
    hooks_file="hooks/aftermath.json",
    events={
        "SessionStart": None,
        # PostToolUse does not run for commands that fail.
        "PreToolUse": "^(execute_bash|fs_write|fs_append|str_replace|delete_file|mcp_.*)$",
        "Stop": None,
    },
    add_hooks=_add,
    remove_hooks=_remove,
)
