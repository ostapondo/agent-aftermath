"""Payloads as in https://docs.github.com/en/copilot/reference/hooks-reference."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from aftermath import hook_settings
from aftermath.agents.copilot_cli import COPILOT_CLI
from aftermath.storage import Store
from tests.conftest import assert_mentions

SESSION = "0b2f7c1e-5a64-4c39-9d5e-7a1f0c3b2d11"


def send(event: str, **details: Any) -> str:
    """Run the installed command the way Copilot does."""
    [entry] = json.loads(COPILOT_CLI.hooks_path().read_text())["hooks"][event]
    assert entry["timeout"] == 60
    assert "tool_name" not in details or re.fullmatch(entry["matcher"], details["tool_name"])
    payload = {
        "hook_event_name": event,
        "session_id": SESSION,
        "timestamp": "2026-12-31T10:00:00.000Z",
        "cwd": "/",
        **details,
    }
    result = subprocess.run(
        ["bash", "-c", entry["command"]], input=json.dumps(payload), capture_output=True, text=True
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


def stop(**details: Any) -> str:
    return send("Stop", stop_reason="end_turn", stop_hook_active=False, **details)


@pytest.fixture(autouse=True)
def session(home: Path) -> None:
    hook_settings.install(COPILOT_CLI)
    assert send("SessionStart", source="new") == ""


def test_copilot_is_asked_to_clean_up(home: Path) -> None:
    (home / ".zshrc").write_text("x")
    command = {"command": "echo x > ~/.zshrc", "description": "Edit"}
    assert send("PostToolUse", tool_name="bash", tool_input=command) == ""

    answer = json.loads(stop())

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: echo)" in answer["reason"]
    assert stop() == ""

    (home / ".npmrc").write_text("x")
    failed = {"command": "echo x > ~/.npmrc; false"}
    send("PostToolUseFailure", tool_name="bash", tool_input=failed, error="exit code 1")
    assert "~/.npmrc (mentioned in: echo, false)" in stop()


def test_subagent_is_not_sent_back_to_work(home: Path) -> None:
    (home / ".zshrc").write_text("x")

    assert stop(agent_id="agent-1", agent_type="code-review") == ""
    assert "~/.zshrc" in stop()


def test_arguments_in_text_form_are_understood_without_file_content(home: Path) -> None:
    (home / ".zshrc").write_text("x")
    patch = f"*** Begin Patch\n*** Add File: {home}/.zshrc\n+PIN wxyz\n*** End Patch\n"
    send("PostToolUse", tool_name="apply_patch", tool_input=patch)
    created = json.dumps({"path": f"{home}/.npmrc", "file_text": "PIN wxyz"})
    send("PostToolUse", tool_name="create", tool_input=created)
    send("PostToolUse", tool_name="create", tool_input="PIN wxyz")

    actions = Store().session(SESSION).actions()
    assert_mentions(actions, [f"{home}/.zshrc", f"{home}/.npmrc"])
    assert "~/.zshrc (mentioned in: " in stop()


def test_reading_with_an_mcp_tool_is_no_evidence(home: Path) -> None:
    path = {"path": f"{home}/.zshrc"}
    send("PostToolUse", tool_name="my-files-read_file", tool_input=path)
    assert Store().session(SESSION).actions() == []

    # The name of the server says nothing about the tool.
    send("PostToolUse", tool_name="my-list-write_file", tool_input=path)
    actions = Store().session(SESSION).actions()
    assert_mentions(actions, [f"{home}/.zshrc"])


def test_hooks_run_for_tools_that_change_something() -> None:
    matcher = COPILOT_CLI.events["PostToolUse"]
    assert matcher
    for tool in ("bash", "Bash", "create", "apply_patch", "github-mcp-server-create_issue"):
        assert re.fullmatch(matcher, tool)
    for tool in ("view", "Read", "read_bash", "web_fetch", "ask_user"):
        assert not re.fullmatch(matcher, tool)


def test_hooks_that_the_user_added_to_our_file_survive() -> None:
    path = COPILOT_CLI.hooks_path()
    settings = json.loads(path.read_text())
    mine = {"type": "command", "bash": "notify"}
    settings["hooks"]["Stop"].append(mine)
    path.write_text(json.dumps(settings))

    hook_settings.remove(COPILOT_CLI)

    assert json.loads(path.read_text()) == {"version": 1, "hooks": {"Stop": [mine]}}


def test_our_file_goes_to_the_trash() -> None:
    hook_settings.remove(COPILOT_CLI)

    assert not COPILOT_CLI.hooks_path().exists()
    assert len(list((Store().root / "trash").glob("*/aftermath.json"))) == 1
