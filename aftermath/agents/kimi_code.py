# Documentation: https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/customization/hooks.md

import json
import re
import tomllib
from typing import Any

from aftermath.agents.agent import Agent, Event
from aftermath.agents.agent import read_event as read_like_claude_code
from aftermath.agents.json_hooks import is_ours

_TOOLS = "^(Bash|Write|Edit|mcp__.*)$"
# One of our hooks, with the empty line before it. Kimi Code may write it in its own style.
_SETTING = r"(?:\w+ *=.*(?:\n|\Z))"
_OUR_HOOK = re.compile(
    rf"(?:^\r?\n)?^\[\[hooks\]\]\r?\n{_SETTING}*?"
    rf"command *=.* -m aftermath\.hooks kimi-code.\r?\n{_SETTING}*",
    re.MULTILINE,
)


def _add(text: str, events: dict[str, str | None], command: str) -> str:
    text = _remove(text)
    if text and not text.endswith("\n"):
        text += "\n"
    for event, tools in events.items():
        hook = {"event": event, **({"matcher": tools} if tools else {}), "command": command}
        lines = [
            f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in hook.items()
        ]
        # The default of 30 seconds is short when a package manager is slow.
        text += "\n[[hooks]]\n" + "".join(lines) + "timeout = 60\n"
    tomllib.loads(text)  # Fails if the user lists hooks in another way, such as `hooks = []`.
    return text


def _remove(text: str) -> str:
    """Edit the text itself, because the standard library cannot write TOML."""
    settings = tomllib.loads(text)
    hooks = settings.get("hooks", [])
    # Kimi Code rejects hooks of any other form, but they are for the user to correct.
    ours = [h for h in hooks if isinstance(h, dict) and is_ours(str(h.get("command")))]
    if not ours:
        return text
    others = [hook for hook in hooks if hook not in ours]
    text = _OUR_HOOK.sub("", text)
    if {"hooks": [], **tomllib.loads(text)} != {**settings, "hooks": others}:
        raise ValueError("cannot take out only the hooks of aftermath, so remove them by hand")
    return text


def _read_event(payload: dict[str, Any]) -> Event | None:
    event = read_like_claude_code(payload)
    # The main agent answers for its subagents, which share its session.
    if event and event.moment == "stop" and payload.get("agent_id", "main") != "main":
        return None
    return event


def _ask(instructions: str) -> None:
    decision = {"permissionDecision": "deny", "permissionDecisionReason": instructions}
    print(json.dumps({"hookSpecificOutput": decision}))


KIMI_CODE = Agent(
    id="kimi-code",
    name="Kimi Code",
    folder="~/.kimi-code",
    folder_variable="KIMI_CODE_HOME",
    watched=("config.toml", "mcp.json", "AGENTS.md"),
    hooks_file="config.toml",
    events={
        "SessionStart": None,
        "PostToolUse": _TOOLS,
        "PostToolUseFailure": _TOOLS,
        "Stop": None,
    },
    add_hooks=_add,
    remove_hooks=_remove,
    read_event=_read_event,
    ask=_ask,
)
