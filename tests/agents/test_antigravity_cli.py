import json
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from aftermath import hook_settings
from aftermath.agents.antigravity_cli import ANTIGRAVITY_CLI
from aftermath.storage import Store
from tests.conftest import assert_mentions

ID = "ec33ebf9-0cba-4100-8142-c61503f6c587"


@pytest.fixture(autouse=True)
def installed() -> None:
    hook_settings.install(ANTIGRAVITY_CLI)


def send(event: str, conversation: str = ID, **details: Any) -> str:
    """Run the installed hook command the way Antigravity does."""
    [entry] = json.loads(ANTIGRAVITY_CLI.hooks_path().read_text())["aftermath"][event]
    handler = entry["hooks"][0] if event == "PostToolUse" else entry
    payload = {
        "hookEventName": event,
        "cwd": "/workspace/project",
        "conversationId": conversation,
        "rootConversationId": ID,
        "workspacePaths": ["/workspace/project"],
        **details,
    }
    result = subprocess.run(
        shlex.split(handler["command"]), input=json.dumps(payload), capture_output=True, text=True
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


def is_matched(tool: str) -> bool:
    [group] = json.loads(ANTIGRAVITY_CLI.hooks_path().read_text())["aftermath"]["PostToolUse"]
    return bool(re.search(group["matcher"], tool))


def use_tool(tool: str, conversation: str = ID, **arguments: Any) -> str:
    assert is_matched(tool)
    call = {"id": "toolu_01", "name": tool, "args": arguments}
    return send("PostToolUse", conversation, toolCall=call, stepIdx=5, result="", error="")


def stop(conversation: str = ID, reason: str = "NO_TOOL_CALL", *, continued: bool = False) -> str:
    return send(
        "Stop",
        conversation,
        executionNum=int(continued),
        terminationReason=reason,
        fullyIdle=True,
        continuationActive=continued,
    )


def test_agent_is_asked_to_clean_up(home: Path) -> None:
    assert send("SessionStart") == ""
    (home / ".zshrc").write_text("x")
    assert use_tool("run_command", CommandLine="echo x > ~/.zshrc", WaitMsBeforeAsync=5000) == "{}"

    assert stop(continued=True) == ""
    answer = json.loads(stop())

    assert answer["decision"] == "continue"
    assert "~/.zshrc (mentioned in: echo)" in answer["reason"]
    assert stop() == ""


def test_only_paths_of_files_are_kept(home: Path) -> None:
    send("SessionStart")
    path = f"{home}/.zshrc"
    use_tool("write_file", Path=path, Content="PIN 1234", Overwrite=True)
    use_tool("edit_file", Path=path, Target="/PIN 1234", Replacement="/PIN 1234")
    for tool in ("read_file", "write_file"):
        use_tool("call_mcp_tool", ServerName="fs", ToolName=tool, Arguments={"path": path})
        use_tool(f"mcp_fs_{tool}", path=path)

    actions = Store().session(ID).actions()
    assert_mentions(actions, [path] * 4)
    assert not is_matched("read_file")


def test_agent_is_not_asked_after_the_user_cancelled(home: Path) -> None:
    send("SessionStart")
    (home / ".zshrc").write_text("x")

    assert stop(reason="USER_CANCELED") == ""
    assert "~/.zshrc" in stop()


def test_main_agent_answers_for_its_subagents(home: Path) -> None:
    send("SessionStart")
    send("SessionStart", "subagent")
    (home / ".zshrc").write_text("x")
    use_tool("run_command", "subagent", CommandLine="echo x > ~/.zshrc")

    assert stop("subagent") == ""
    assert "~/.zshrc (mentioned in: echo" in stop()


def test_other_hooks_are_kept() -> None:
    path = ANTIGRAVITY_CLI.hooks_path()
    others = {"my-linter": {"PostToolUse": [{"hooks": [{"command": "lint"}]}]}}
    path.write_text(json.dumps(others))

    hook_settings.install(ANTIGRAVITY_CLI)
    assert set(json.loads(path.read_text())) == {"my-linter", "aftermath"}
    hook_settings.remove(ANTIGRAVITY_CLI)

    assert json.loads(path.read_text()) == others
