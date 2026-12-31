import json
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from aftermath import hook_settings
from aftermath.agents.goose import GOOSE
from aftermath.storage import Store
from tests.conftest import assert_mentions


@pytest.fixture
def hooks_file(home: Path) -> Path:
    hook_settings.install(GOOSE)
    return home / ".agents/plugins/aftermath/hooks/hooks.json"


def send(hooks_file: Path, event: str, **details: Any) -> str:
    """Run the installed hook command the way Goose does."""
    [group] = json.loads(hooks_file.read_text())["hooks"][event]
    assert re.search(group.get("matcher", ""), details.get("matcher_context", ""))
    payload = {"event": event, "session_id": "abc-123", **details}
    result = subprocess.run(
        shlex.split(group["hooks"][0]["command"]),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


def use_tool(hooks_file: Path, tool: str, **tool_input: Any) -> str:
    details = {"matcher_context": tool, "tool_name": tool, "tool_input": tool_input}
    return send(hooks_file, "PostToolUse", **details, tool_output={"isError": False})


def test_agent_is_asked_to_clean_up(home: Path, hooks_file: Path) -> None:
    assert send(hooks_file, "SessionStart") == ""
    (home / ".zshrc").write_text("x")
    assert use_tool(hooks_file, "shell", command="echo x > ~/.zshrc") == ""

    answer = json.loads(send(hooks_file, "Stop", last_assistant_message="Done."))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: echo)" in answer["reason"]
    assert send(hooks_file, "Stop", last_assistant_message="Done.") == ""


def test_only_paths_of_changed_files_are_kept(home: Path, hooks_file: Path) -> None:
    send(hooks_file, "SessionStart")
    path = f"{home}/.zshrc"
    use_tool(hooks_file, "write", path=path, content="/PIN 1234")
    use_tool(hooks_file, "edit", path=path, before="/PIN 1234", after="/PIN 1234")
    for tool in ("fs__read_file", "fs__write_file"):
        use_tool(hooks_file, tool, path=path)

    actions = Store().session("abc-123").actions()
    assert_mentions(actions, [path] * 3)


@pytest.mark.parametrize("event", ["PostToolUse", "PostToolUseFailure"])
def test_hooks_run_only_for_tools_that_may_change_something(hooks_file: Path, event: str) -> None:
    [group] = json.loads(hooks_file.read_text())["hooks"][event]

    for tool in ("shell", "write", "edit", "github__create_issue"):
        assert re.search(group["matcher"], tool)
    assert not re.search(group["matcher"], "read_image")


def test_file_is_only_taken_away_if_the_user_added_nothing(home: Path, hooks_file: Path) -> None:
    hooks = json.loads(hooks_file.read_text())
    # Goose would stop a hook after 30 seconds, and a slow package manager may take longer.
    assert hooks["hooks"]["SessionStart"][0]["hooks"][0]["timeout"] == 60
    mine = {"hooks": [{"command": "notify"}]}
    hooks["hooks"]["Stop"].append(mine)
    hooks_file.write_text(json.dumps(hooks))

    hook_settings.remove(GOOSE)
    assert json.loads(hooks_file.read_text()) == {"hooks": {"Stop": [mine]}}

    hooks_file.unlink()
    hook_settings.install(GOOSE)
    hook_settings.remove(GOOSE)
    # Goose takes every folder in there for a plugin.
    assert list((home / ".agents/plugins").iterdir()) == []
