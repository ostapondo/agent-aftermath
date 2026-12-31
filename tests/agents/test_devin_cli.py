"""Payloads as in https://docs.devin.ai/cli/extensibility/hooks/lifecycle-hooks.md."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from aftermath import hook_settings
from aftermath.agents.agent import Agent
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.agents.devin_cli import DEVIN_CLI
from aftermath.cli import app
from aftermath.storage import Store

SESSION = "3f8d1c2a-6b1e-4f57-8a43-0c9d2e7b5f10"


def runs_for(agent: Agent, tool: str) -> bool:
    [group] = json.loads(agent.hooks_path().read_text())["hooks"]["PostToolUse"]
    return bool(re.search(group["matcher"], tool))


def send(agent: Agent, event: str, **details: Any) -> str:
    """Run the installed command the way Devin does."""
    assert "tool_name" not in details or runs_for(agent, details["tool_name"])
    [group] = json.loads(agent.hooks_path().read_text())["hooks"][event]
    [hook] = group["hooks"]
    assert hook["timeout"] >= 60
    payload = {"hook_event_name": event, "session_id": SESSION, **details}
    result = subprocess.run(
        ["sh", "-c", hook["command"]], input=json.dumps(payload), capture_output=True, text=True
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


# Devin also runs the hooks of Claude Code.
both_hooks = pytest.mark.parametrize("agent", [DEVIN_CLI, CLAUDE_CODE], ids=lambda agent: agent.id)


@both_hooks
def test_devin_is_asked_to_clean_up(home: Path, agent: Agent) -> None:
    hook_settings.install(agent)
    assert send(agent, "SessionStart", source="startup") == ""
    (home / ".zshrc").write_text("x")
    command = {"command": "echo x > ~/.zshrc; false", "shell_id": "main"}
    response = {"success": False, "output": "", "error": "exit code 1"}
    tool = {"tool_name": "exec", "tool_input": command, "tool_response": response}
    assert send(agent, "PostToolUse", **tool) == ""
    written = {"file_path": f"{home}/.npmrc", "content": "PIN 1234"}
    assert send(agent, "PostToolUse", tool_name="write", tool_input=written) == ""

    answer = json.loads(send(agent, "Stop", stop_hook_active=False))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: echo x > ~/.zshrc; false)" in answer["reason"]
    assert "1234" not in " ".join(Store().session(SESSION).actions())


@both_hooks
def test_hooks_run_for_tools_that_change_something(agent: Agent) -> None:
    hook_settings.install(agent)

    for tool in ("edit", "apply_patch", "notebook_edit", "mcp_call_tool", "mcp__files__edit"):
        assert runs_for(agent, tool)
    for tool in ("read", "notebook_read", "grep", "get_output", "mcp_list_tools"):
        assert not runs_for(agent, tool)


def test_settings_with_comments_are_left_alone(home: Path) -> None:
    settings = DEVIN_CLI.hooks_path()
    settings.parent.mkdir(parents=True)
    settings.write_text('{"show_hints": true} // Tips')

    assert CliRunner().invoke(app, ["install-hooks"]).exit_code == 2
    assert settings.read_text() == '{"show_hints": true} // Tips'

    (home / ".claude").mkdir()
    # The hooks of Claude Code are enough.
    assert CliRunner().invoke(app, ["install-hooks"]).exit_code == 0
