import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from aftermath import hook_settings
from aftermath.agents.kiro_cli import KIRO_CLI


@pytest.fixture
def hooks_file(home: Path) -> Path:
    hook_settings.install(KIRO_CLI)
    return home / ".kiro/hooks/aftermath.json"


def send(hooks_file: Path, trigger: str, **details: Any) -> str:
    """Run the installed hook command the way Kiro does."""
    settings = json.loads(hooks_file.read_text())
    assert settings["version"] == "v1"
    [hook] = [hook for hook in settings["hooks"] if hook["trigger"] == trigger]
    assert re.search(hook.get("matcher", ""), details.get("tool_name", ""))
    payload = {
        "hook_event_name": trigger,
        "cwd": "/current/working/directory",
        "session_id": "abc123-def456-789",
        **details,
    }
    result = subprocess.run(
        hook["action"]["command"],
        shell=True,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


def test_agent_is_asked_to_clean_up(home: Path, hooks_file: Path) -> None:
    # Kiro would add any output to what the model reads.
    assert send(hooks_file, "SessionStart") == ""
    (home / ".zshrc").write_text("PIN 1234")
    path = f"{home}/.zshrc"
    for tool, tool_input in {
        "execute_bash": {"command": "echo x > ~/.zshrc"},
        "fs_write": {"path": path, "text": "/PIN 1234"},
        "str_replace": {"path": path, "oldStr": "/PIN 1234", "newStr": "/PIN 1234"},
    }.items():
        assert send(hooks_file, "PreToolUse", tool_name=tool, tool_input=tool_input) == ""

    answer = json.loads(send(hooks_file, "Stop"))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: " in answer["reason"]
    assert send(hooks_file, "Stop") == ""
    [log] = home.rglob("actions.jsonl")
    assert "echo x > ~/.zshrc" in log.read_text()
    assert "PIN" not in log.read_text()


def test_failing_hook_does_not_disturb_the_agent(home: Path, hooks_file: Path) -> None:
    send(hooks_file, "SessionStart")
    for file in home.rglob("abc123-def456-789/*"):
        file.write_text("{damaged")

    assert send(hooks_file, "Stop") == ""

    hooks_file.write_text(hooks_file.read_text().replace(sys.executable, "/gone/python"))
    assert "/gone/python" in hooks_file.read_text()
    assert send(hooks_file, "PreToolUse", tool_name="execute_bash", tool_input={}) == ""
    assert send(hooks_file, "Stop") == ""


def test_hooks_run_only_for_tools_that_may_change_something(hooks_file: Path) -> None:
    [tools] = [h["matcher"] for h in json.loads(hooks_file.read_text())["hooks"] if "matcher" in h]

    for tool in ("execute_bash", "fs_append", "delete_file", "mcp_github_create_issue"):
        assert re.search(tools, tool)
    assert not re.search(tools, "read_file")


def test_file_is_only_taken_away_if_the_user_added_nothing(hooks_file: Path) -> None:
    settings = json.loads(hooks_file.read_text())
    mine = {"name": "x", "trigger": "Stop", "action": {"type": "agent", "prompt": "Run the tests"}}
    settings["hooks"].insert(0, mine)
    hooks_file.write_text(json.dumps(settings))

    hook_settings.install(KIRO_CLI)
    assert len(json.loads(hooks_file.read_text())["hooks"]) == 4
    hook_settings.remove(KIRO_CLI)
    assert json.loads(hooks_file.read_text()) == {"version": "v1", "hooks": [mine]}

    hooks_file.unlink()
    hook_settings.install(KIRO_CLI)
    hook_settings.remove(KIRO_CLI)
    assert not hooks_file.exists()
