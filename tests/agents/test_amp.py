import sys
from pathlib import Path
from typing import Any

import pytest
from javascript import needs_javascript, play

from aftermath import hook_settings
from aftermath.agents.amp import AMP
from aftermath.storage import Store
from tests.conftest import assert_mentions

START = {"on": "agent.start", "thread": {"id": "T-main"}, "message": "Hello", "id": 1}
END = {"on": "agent.end", "thread": {"id": "T-main"}, "message": "Hello", "status": "done"}
SUB_AGENT = {"thread": {"id": "T-sub"}}


def tool(name: str, tool_input: dict[str, Any], **details: Any) -> dict[str, Any]:
    event = {"on": "tool.result", "thread": {"id": "T-main"}, "status": "done"}
    return {**event, "tool": name, "input": tool_input, **details}


@needs_javascript
def test_agent_is_asked_once_to_clean_up(home: Path) -> None:
    hook_settings.install(AMP)
    zshrc = str(home / ".zshrc")
    shell = tool("shell_command", {"command": "echo x >> ~/.zshrc"}, changes=zshrc)

    started, result, asked, asked_again = play(AMP, START, shell, END, END)

    assert (started, result, asked_again) == ({}, None, None)
    assert asked["action"] == "continue"
    assert "~/.zshrc (mentioned in: echo)" in asked["userMessage"]


@needs_javascript
def test_work_of_a_sub_agent_belongs_to_the_main_thread(home: Path) -> None:
    hook_settings.install(AMP)
    zshrc = str(home / ".zshrc")
    edit = tool("edit_file", {"path": zshrc, "new_str": "PIN 1234"}, changes=zshrc, **SUB_AGENT)

    *_, sub_agent, main = play(AMP, START, edit, {**END, **SUB_AGENT}, END)

    assert sub_agent is None
    assert "~/.zshrc (mentioned in: " in main["userMessage"]
    actions = Store().session("T-main").actions()
    assert_mentions(actions, [zshrc])


@needs_javascript
def test_sub_agent_of_a_sub_agent_belongs_to_the_main_thread(home: Path) -> None:
    hook_settings.install(AMP)
    deep = {"thread": {"id": "T-deep"}}
    starts = (START, {**START, **SUB_AGENT}, {**START, **deep})
    shell = tool("shell_command", {"command": "true"}, changes=str(home / ".zshrc"), **deep)

    *_, deep_end, sub_end, main_end = play(
        AMP, *starts, shell, {**END, **deep}, {**END, **SUB_AGENT}, END
    )

    assert (deep_end, sub_end) == (None, None)
    assert "~/.zshrc" in main_end["userMessage"]
    assert [action.label for action in Store().session("T-main").actions()] == ["true"]


@needs_javascript
def test_finding_waits_when_the_user_stops_the_agent(home: Path) -> None:
    hook_settings.install(AMP)
    shell = tool("shell_command", {"command": "true"}, changes=str(home / ".zshrc"))

    *_, stopped, done = play(AMP, START, shell, {**END, "status": "cancelled"}, END)

    assert stopped is None
    assert "~/.zshrc" in done["userMessage"]


@needs_javascript
def test_only_changes_are_logged(home: Path) -> None:
    hook_settings.install(AMP)
    path = {"path": f"{home}/.zshrc"}

    reading = [tool(name, path) for name in ("Read", "mcp__files__read_file")]
    play(AMP, START, *reading, tool("mcp__files__move_file", path))

    actions = Store().session("T-main").actions()
    assert_mentions(actions, [f"{home}/.zshrc"])


@needs_javascript
def test_missing_python_does_not_disturb(monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "executable", "/no/such/python")
        hook_settings.install(AMP)

    steps = (START, tool("shell_command", {"command": "true"}), END)
    assert play(AMP, *steps) == [{}, None, None]


@needs_javascript
def test_agent_is_never_asked_twice_in_a_row(home: Path) -> None:
    hook_settings.install(AMP)
    first, second = (
        tool("shell_command", {"command": "true"}, changes=str(home / name))
        for name in (".zshrc", ".profile")
    )

    *_, asked, _, silent, later = play(AMP, START, first, END, second, END, END)

    assert "~/.zshrc" in asked["userMessage"]
    assert silent is None
    assert "~/.profile" in later["userMessage"]
