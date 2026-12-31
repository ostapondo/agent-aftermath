"""Payloads as in https://github.com/xai-org/grok-build, xai-grok-hooks/src/event.rs."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from aftermath import hook_settings
from aftermath.agents.agent import Agent
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.agents.grok_build import GROK_BUILD
from aftermath.storage import Store

SESSION = "019b2f7c-1e5a-7c39-9d5e-7a1f0c3b2d11"
# From xai-grok-tools/src/types/claude_alias.rs: a matcher may name a tool in either way.
CLAUDE_NAMES = {"run_terminal_command": "Bash", "search_replace": "Edit", "read_file": "Read"}


def runs_for(agent: Agent, event: str, tool: str) -> bool:
    [group] = json.loads(agent.hooks_path().read_text())["hooks"][event]
    names = (tool, CLAUDE_NAMES.get(tool, tool))
    return any(re.search(group["matcher"], name) for name in names)


def send(agent: Agent, event: str, **details: Any) -> str:
    """Run the installed command the way Grok Build does."""
    assert "toolName" not in details or runs_for(agent, event, details["toolName"])
    [group] = json.loads(agent.hooks_path().read_text())["hooks"][event]
    [hook] = group["hooks"]
    assert hook["timeout"] >= 60
    snake_case = {"toolName": "tool_name", "toolInput": "tool_input"}
    payload = {
        "hookEventName": re.sub("(?<!^)(?=[A-Z])", "_", event).lower(),
        "hook_event_name": event,
        "sessionId": SESSION,
        "session_id": SESSION,
        "cwd": "/project",
        "workspaceRoot": "/project",
        **details,
        **{snake_case[key]: value for key, value in details.items() if key in snake_case},
    }
    result = subprocess.run(
        ["sh", "-c", hook["command"]], input=json.dumps(payload), capture_output=True, text=True
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


# Grok Build also runs the hooks of Claude Code.
both_hooks = pytest.mark.parametrize("agent", [GROK_BUILD, CLAUDE_CODE], ids=lambda agent: agent.id)


@both_hooks
def test_grok_build_is_asked_to_clean_up(home: Path, agent: Agent) -> None:
    hook_settings.install(agent)
    send(agent, "SessionStart", source="startup")
    (home / ".zshrc").write_text("x")
    command = {"command": "echo x > ~/.zshrc"}
    assert send(agent, "PostToolUse", toolName="run_terminal_command", toolInput=command) == ""
    edit = {"file_path": f"{home}/.npmrc", "new_string": "PIN 1234"}
    send(agent, "PostToolUse", toolName="search_replace", toolInput=edit)

    assert send(agent, "Stop", reason="end_turn", stopHookActive=True) == ""
    (home / ".zshrc").write_text("y")
    path = {"path": f"{home}/.zshrc"}
    send(agent, "PostToolUseFailure", toolName="files__write_file", toolInput=path, error="x")
    answer = json.loads(send(agent, "Stop", reason="end_turn", stopHookActive=False))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: " in answer["reason"]
    assert "1234" not in " ".join(Store().session(SESSION).actions())


@both_hooks
def test_reading_is_no_evidence(home: Path, agent: Agent) -> None:
    hook_settings.install(agent)
    send(agent, "SessionStart", source="startup")
    assert not runs_for(agent, "PostToolUse", "read_file")

    path = {"path": f"{home}/.zshrc"}
    send(agent, "PostToolUse", toolName="files__read_file", toolInput=path)
    assert Store().session(SESSION).actions() == []


def test_our_file_goes_to_the_trash_unless_the_user_added_hooks() -> None:
    hook_settings.install(GROK_BUILD)
    hook_settings.remove(GROK_BUILD)
    assert not GROK_BUILD.hooks_path().exists()
    assert len(list((Store().root / "trash").glob("*/aftermath.json"))) == 1

    hook_settings.install(GROK_BUILD)
    settings = json.loads(GROK_BUILD.hooks_path().read_text())
    mine = {"hooks": [{"type": "command", "command": "notify"}]}
    settings["hooks"]["Stop"].append(mine)
    GROK_BUILD.hooks_path().write_text(json.dumps(settings))
    hook_settings.remove(GROK_BUILD)
    assert json.loads(GROK_BUILD.hooks_path().read_text()) == {"hooks": {"Stop": [mine]}}
