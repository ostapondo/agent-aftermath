"""Payloads as in https://cursor.com/docs/hooks.md."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from aftermath import hook_settings
from aftermath.agents.agent import Agent
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.agents.cursor import CURSOR
from aftermath.storage import Store
from tests.conftest import assert_mentions

CONVERSATION = "668320d2-2fd8-4888-b33c-2a466fec86e7"


def installed(agent: Agent, event: str) -> dict[str, Any]:
    """Find the hook that Cursor runs for one of its events."""
    name = event if agent is CURSOR else event[0].upper() + event[1:]
    [entry] = json.loads(agent.hooks_path().read_text())["hooks"][name]
    return {**entry, **entry["hooks"][0]} if "hooks" in entry else entry


def send(agent: Agent, event: str, **details: Any) -> str:
    """Run the installed command the way Cursor does."""
    hook = installed(agent, event)
    assert "tool_name" not in details or re.search(hook["matcher"], details["tool_name"])
    payload = {
        "conversation_id": CONVERSATION,
        "generation_id": "490b90b7-a2ce-4c2c-bb76-cb77b125df2f",
        "hook_event_name": event,
        "cursor_version": "3.0.0",
        "workspace_roots": ["/project"],
        **details,
    }
    result = subprocess.run(
        ["sh", "-c", hook["command"]], input=json.dumps(payload), capture_output=True, text=True
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


# Cursor also runs the hooks of Claude Code.
both_hooks = pytest.mark.parametrize("agent", [CURSOR, CLAUDE_CODE], ids=lambda agent: agent.id)


@both_hooks
def test_cursor_is_asked_to_clean_up(home: Path, agent: Agent) -> None:
    hook_settings.install(agent)
    send(agent, "sessionStart", session_id=CONVERSATION, composer_mode="agent")
    (home / ".zshrc").write_text("x")
    command = {"command": "echo x > ~/.zshrc", "working_directory": "/project"}
    assert send(agent, "postToolUse", tool_name="Shell", tool_input=command) == ""
    (home / ".npmrc").write_text("x")
    failed = {"command": "echo x > ~/.npmrc; false"}
    send(agent, "postToolUseFailure", tool_name="Shell", tool_input=failed, failure_type="error")
    written = {"file_path": f"{home}/.profile", "contents": "PIN wxyz"}
    send(agent, "postToolUse", tool_name="Write", tool_input=written)

    assert send(agent, "stop", status="aborted", loop_count=0) == ""
    answer = json.loads(send(agent, "stop", status="completed", loop_count=0))

    if agent is CURSOR:
        instructions = answer["followup_message"]
    else:
        assert answer["decision"] == "block"
        instructions = answer["reason"]
    assert "~/.zshrc (mentioned in: echo)" in instructions
    assert "~/.npmrc (mentioned in: echo, false)" in instructions
    assert "wxyz" not in str(Store().session(CONVERSATION).actions())
    assert send(agent, "stop", status="completed", loop_count=1) == ""


@both_hooks
def test_reading_is_no_evidence(home: Path, agent: Agent) -> None:
    hook_settings.install(agent)
    send(agent, "sessionStart", session_id=CONVERSATION)
    assert not re.search(installed(agent, "postToolUse")["matcher"], "Read")
    path = {"path": f"{home}/.zshrc"}
    send(agent, "postToolUse", tool_name="MCP:read_file", tool_input=path)
    assert Store().session(CONVERSATION).actions() == []

    send(agent, "postToolUse", tool_name="MCP:write_file", tool_input=path)
    actions = Store().session(CONVERSATION).actions()
    assert_mentions(actions, [f"{home}/.zshrc"])


def test_grok_build_in_the_terminal_does_not_use_up_the_answer(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook_settings.install(CURSOR)
    send(CURSOR, "sessionStart", session_id=CONVERSATION)
    (home / ".zshrc").write_text("x")

    with monkeypatch.context() as patch:
        patch.setenv("GROK_HOOK_EVENT", "stop")
        assert send(CURSOR, "stop", status="completed") == ""
    assert "~/.zshrc" in send(CURSOR, "stop", status="completed")


def test_hooks_have_enough_time() -> None:
    hook_settings.install(CURSOR)

    assert all(installed(CURSOR, event)["timeout"] == 60 for event in CURSOR.events)


def test_hooks_of_the_user_stay_when_ours_are_removed() -> None:
    mine = {"version": 1, "hooks": {"stop": [{"command": "./audit.sh"}], "preCompact": []}}
    path = CURSOR.hooks_path()
    path.parent.mkdir()
    path.write_text(json.dumps(mine))

    hook_settings.install(CURSOR)
    assert len(json.loads(path.read_text())["hooks"]["stop"]) == 2
    hook_settings.remove(CURSOR)

    assert json.loads(path.read_text()) == mine
