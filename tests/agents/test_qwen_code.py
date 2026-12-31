import json
import re
from pathlib import Path

import pytest
from test_hooks import send

from aftermath import hook_settings
from aftermath.agents.qwen_code import QWEN_CODE
from aftermath.storage import Store


@pytest.mark.parametrize(
    ("event", "tool", "tool_input", "evidence"),
    [
        (
            "PostToolUse",
            "run_shell_command",
            {"command": "echo x > ~/.zshrc", "is_background": False},
            "echo x > ~/.zshrc",
        ),
        (
            "PostToolUseFailure",
            "run_shell_command",
            {"command": "echo x > ~/.zshrc; false"},
            "echo x > ~/.zshrc; false",
        ),
        (
            "PostToolUse",
            "write_file",
            {"file_path": "~/.zshrc", "content": "PIN 1234"},
            "~/.zshrc",
        ),
        (
            "PostToolUse",
            "edit",
            {"file_path": "~/.zshrc", "old_string": "", "new_string": "PIN 1234"},
            "~/.zshrc",
        ),
    ],
)
def test_qwen_code_is_asked_to_clean_up(
    home: Path, event: str, tool: str, tool_input: dict[str, object], evidence: str
) -> None:
    hook_settings.install(QWEN_CODE)
    settings = home / ".qwen/settings.json"
    assert send(settings, "SessionStart", source="startup", permission_mode="default") == ""
    (home / ".zshrc").write_text("x")
    assert send(settings, event, tool_name=tool, tool_input=tool_input) == ""

    answer = json.loads(send(settings, "Stop", stop_hook_active=False))

    assert answer["decision"] == "block"
    assert f"~/.zshrc (mentioned in: {evidence})" in answer["reason"]
    assert "1234" not in str(Store().session("abc-123").actions())
    assert send(settings, "Stop", stop_hook_active=True) == ""


def test_hooks_run_for_the_tools_that_change_something() -> None:
    for event in ("PostToolUse", "PostToolUseFailure"):
        matcher = QWEN_CODE.events[event]
        assert matcher
        for tool in ("run_shell_command", "monitor", "write_file", "edit", "mcp__files__move"):
            assert re.search(matcher, tool)
        for tool in ("read_file", "todo_write", "grep_search"):
            assert not re.search(matcher, tool)


def test_moved_settings_are_used(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QWEN_HOME", str(home / "moved"))

    hook_settings.install(QWEN_CODE)

    assert (home / "moved/settings.json").exists()
    assert not (home / ".qwen").exists()
