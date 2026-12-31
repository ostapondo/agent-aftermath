import json
import re
from pathlib import Path

import pytest
from test_hooks import send

from aftermath import hook_settings
from aftermath.agents.factory_droid import FACTORY_DROID
from aftermath.storage import Store


@pytest.fixture
def settings(home: Path) -> Path:
    hook_settings.install(FACTORY_DROID)
    return home / ".factory/settings.local.json"


@pytest.mark.parametrize(
    ("tool", "tool_input", "evidence"),
    [
        ("Execute", {"command": "echo x > ~/.zshrc"}, "echo x > ~/.zshrc"),
        ("Create", {"file_path": "~/.zshrc", "content": "PIN 1234"}, "~/.zshrc"),
        (
            "ApplyPatch",
            {"input": "*** Begin Patch\n*** Add File: ~/.zshrc\n+PIN 1234\n*** End Patch"},
            "~/.zshrc",
        ),
        ("ApplyPatch", {"input": "*** Update File: ~/.zshrc\n+PIN 1234"}, "~/.zshrc"),
        ("files___move", {"destination": "~/.zshrc", "note": "PIN 1234"}, "~/.zshrc"),
    ],
)
def test_droid_is_asked_to_clean_up(
    home: Path, settings: Path, tool: str, tool_input: dict[str, str], evidence: str
) -> None:
    # Droid gives the model everything that a hook says at the start.
    assert send(settings, "SessionStart", source="startup", permission_mode="off") == ""
    (home / ".zshrc").write_text("x")
    assert send(settings, "PreToolUse", tool_name=tool, tool_input=tool_input) == ""

    answer = json.loads(send(settings, "Stop", stop_hook_active=False, tool_execution_count=1))

    assert answer["decision"] == "block"
    assert f"~/.zshrc (mentioned in: {evidence})" in answer["reason"]
    assert "1234" not in str(Store().session("abc-123").actions())
    assert send(settings, "Stop", stop_hook_active=True) == ""


def test_parent_is_asked_about_the_work_of_its_subagent(home: Path, settings: Path) -> None:
    send(settings, "SessionStart", "parent")
    send(settings, "SessionStart", "child", calling_session_id="parent")
    (home / ".zshrc").write_text("x")
    command = {"command": "echo x > ~/.zshrc"}
    send(settings, "PreToolUse", "child", tool_name="Execute", tool_input=command)

    answer = send(settings, "Stop", "parent", stop_hook_active=False)

    assert "~/.zshrc (mentioned in: echo x > ~/.zshrc)" in json.loads(answer)["reason"]
    assert "SubagentStop" not in FACTORY_DROID.events


def test_reading_with_an_mcp_tool_is_no_evidence(home: Path, settings: Path) -> None:
    send(settings, "SessionStart")
    path = {"path": f"{home}/.zshrc"}
    send(settings, "PreToolUse", tool_name="files___read_file", tool_input=path)

    assert Store().session("abc-123").actions() == []


def test_hooks_run_for_the_tools_that_change_something() -> None:
    matcher = FACTORY_DROID.events["PreToolUse"]
    assert matcher
    for tool in ("Execute", "Create", "Edit", "ApplyPatch", "files___move"):
        assert re.search(matcher, tool)
    for tool in ("Read", "TodoWrite", "Script"):
        assert not re.search(matcher, tool)
