import json
import re
from pathlib import Path
from typing import Any

import pytest
from test_hooks import send
from typer.testing import CliRunner

from aftermath import hook_settings
from aftermath.agents.gemini_cli import GEMINI_CLI
from aftermath.cli import app
from aftermath.storage import Store


@pytest.fixture
def settings(home: Path) -> Path:
    hook_settings.install(GEMINI_CLI)
    return home / ".gemini/settings.json"


@pytest.mark.parametrize(
    ("details", "evidence"),
    [
        (
            {
                "tool_name": "run_shell_command",
                "tool_input": {"command": "echo x > ~/.zshrc", "is_background": False},
            },
            "echo x > ~/.zshrc",
        ),
        (
            {
                "tool_name": "write_file",
                "tool_input": {"file_path": "~/.zshrc", "content": "PIN 1234"},
            },
            "~/.zshrc",
        ),
        (
            {
                "tool_name": "replace",
                "tool_input": {"file_path": "~/.zshrc", "instruction": "x", "new_string": "1234"},
            },
            "~/.zshrc",
        ),
        (
            {
                "tool_name": "mcp_files_move",
                "tool_input": {"destination": "~/.zshrc", "note": "1234"},
                "mcp_context": {"server_name": "files", "tool_name": "move"},
            },
            "~/.zshrc",
        ),
    ],
)
def test_gemini_is_asked_to_clean_up(
    home: Path, settings: Path, details: dict[str, Any], evidence: str
) -> None:
    assert send(settings, "SessionStart", source="startup") == ""
    (home / ".zshrc").write_text("x")
    assert send(settings, "AfterTool", tool_response={"llmContent": "1234"}, **details) == ""

    answer = json.loads(send(settings, "AfterAgent", prompt="x", stop_hook_active=False))

    assert answer["decision"] == "block"
    assert f"~/.zshrc (mentioned in: {evidence})" in answer["reason"]
    assert "1234" not in str(Store().session("abc-123").actions())
    assert send(settings, "AfterAgent", prompt="x", stop_hook_active=True) == ""


def test_gemini_is_not_asked_again_after_it_has_cleaned_up(home: Path, settings: Path) -> None:
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    command = {"command": "echo x > ~/.zshrc"}
    send(settings, "AfterTool", tool_name="run_shell_command", tool_input=command)
    assert "~/.zshrc" in send(settings, "AfterAgent", stop_hook_active=False)

    (home / ".zshrc").unlink()
    command = {"command": "rm ~/.zshrc"}
    send(settings, "AfterTool", tool_name="run_shell_command", tool_input=command)

    # Gemini CLI forgets our request as soon as the agent uses a tool.
    assert send(settings, "AfterAgent", stop_hook_active=False) == ""


def test_reading_with_an_mcp_tool_is_no_evidence(home: Path, settings: Path) -> None:
    send(settings, "SessionStart")
    send(
        settings,
        "AfterTool",
        tool_name="mcp_my_files_read_file",
        tool_input={"path": f"{home}/.zshrc"},
        mcp_context={"server_name": "my_files", "tool_name": "read_file"},
    )

    assert Store().session("abc-123").actions() == []


def test_hooks_run_for_the_tools_that_change_something() -> None:
    matcher = GEMINI_CLI.events["AfterTool"]
    assert matcher
    for tool in ("run_shell_command", "write_file", "replace", "mcp_files_move"):
        assert re.search(matcher, tool)
    for tool in ("read_file", "write_todos", "read_mcp_resource"):
        assert not re.search(matcher, tool)


def test_moved_settings_are_used(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_CLI_HOME", str(home / "moved"))

    hook_settings.install(GEMINI_CLI)

    assert (home / "moved/.gemini/settings.json").exists()
    assert not (home / ".gemini").exists()


def test_folder_without_the_program_is_not_enough(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / ".gemini").mkdir()
    assert CliRunner().invoke(app, ["install-hooks"]).exit_code == 2
    assert not list((home / ".gemini").iterdir())

    programs = home / "programs"
    programs.mkdir()
    (programs / "gemini").touch(mode=0o755)
    monkeypatch.setenv("PATH", str(programs), prepend=":")

    result = CliRunner().invoke(app, ["install-hooks"])
    assert result.exit_code == 0
    assert "/permissions" in result.output
