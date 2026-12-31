import sys
from pathlib import Path
from typing import Any

import pytest
from javascript import needs_javascript, play

from aftermath import hook_settings
from aftermath.agents.opencode import OPENCODE
from aftermath.storage import Store
from tests.conftest import assert_mentions

PROMPT = {"hook": "session.prompt", "sessionID": "ses_main"}
IDLE = {"hook": "session.experimental.idle", "sessionID": "ses_main", "background": []}


def tool(name: str, tool_input: dict[str, Any], **details: Any) -> dict[str, Any]:
    event = {"hook": "tool.execute.before", "sessionID": "ses_main"}
    return {**event, "tool": name, "input": tool_input, **details}


@needs_javascript
def test_agent_is_asked_once_to_clean_up(home: Path) -> None:
    hook_settings.install(OPENCODE)
    zshrc = str(home / ".zshrc")
    shell = tool("shell", {"command": "echo x >> ~/.zshrc"}, changes=zshrc)

    [message] = play(OPENCODE, PROMPT, shell, IDLE, IDLE)

    assert message["sessionID"] == "ses_main"
    assert "~/.zshrc (mentioned in: echo)" in message["text"]


@needs_javascript
def test_work_of_a_sub_agent_belongs_to_the_main_session(home: Path) -> None:
    hook_settings.install(OPENCODE)
    sub_agent = {"sessionID": "ses_deep"}  # Started by another sub-agent.
    zshrc = str(home / ".zshrc")
    # Without a prompt, the first tool has to wait for the snapshot.
    edit = tool("edit", {"path": zshrc, "newString": "PIN 1234"}, changes=zshrc, **sub_agent)

    assert play(OPENCODE, edit, {**IDLE, **sub_agent}) == []
    [message] = play(OPENCODE, IDLE)

    assert message["sessionID"] == "ses_main"
    assert "~/.zshrc (mentioned in: " in message["text"]
    actions = Store().session("ses_main").actions()
    assert_mentions(actions, [zshrc])


@needs_javascript
def test_agent_is_not_asked_while_sub_agents_work(home: Path) -> None:
    hook_settings.install(OPENCODE)
    shell = tool("shell", {"command": "true"}, changes=str(home / ".zshrc"))
    sub_agent = {"kind": "subagent", "sessionID": "ses_main", "childSessionID": "ses_sub"}
    # A server that was left running must not hold the request back.
    server = {"kind": "shell", "sessionID": "ses_main", "command": "npm start"}

    assert play(OPENCODE, PROMPT, shell, {**IDLE, "background": [server, sub_agent]}) == []
    [message] = play(OPENCODE, {**IDLE, "background": [server]})

    assert "~/.zshrc" in message["text"]


@needs_javascript
def test_only_changes_are_logged_without_file_content(home: Path) -> None:
    hook_settings.install(OPENCODE)
    path = {"path": f"{home}/.zshrc"}
    patch = f"*** Begin Patch\n*** Update File: {home}/.npmrc\n@@\n+PIN 1234\n*** End Patch"

    def files_server(name: str) -> dict[str, Any]:
        info = {"name": name, "options": {"namespace": "files"}}
        return tool(f"files_{name}", path, info=info)

    play(
        OPENCODE,
        tool("read", path),
        tool("write", {"path": f"{home}/.profile", "content": "PIN 1234"}),
        tool("patch", {"patchText": patch}),
        files_server("read_file"),
        files_server("move_file"),
    )

    actions = Store().session("ses_main").actions()
    assert_mentions(actions, ["~/.profile", "~/.npmrc", "~/.zshrc"])
    assert not any(action.mentions("PIN") for action in actions)


@needs_javascript
@pytest.mark.parametrize("program", ["/no/such/python", "/usr/bin/false"])
def test_broken_python_does_not_disturb(program: str, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "executable", program)
        hook_settings.install(OPENCODE)

    # Too long to be sent to a program that has already ended.
    assert play(OPENCODE, PROMPT, tool("shell", {"command": "x" * 100_000}), IDLE) == []


@needs_javascript
def test_hook_that_hangs_is_stopped(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    program = home / "hangs"
    program.write_text("#!/bin/sh\ntrap '' TERM\nexec sleep 100\n")
    program.chmod(0o755)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "executable", str(program))
        hook_settings.install(OPENCODE)
    plugin = OPENCODE.hooks_path()
    assert "timeout: 60_000" in plugin.read_text()
    plugin.write_text(plugin.read_text().replace("timeout: 60_000", "timeout: 1_500"))

    assert play(OPENCODE, PROMPT, IDLE) == []  # play() itself gives up after a minute.


def test_plugin_of_the_user_is_kept() -> None:
    path = OPENCODE.hooks_path()
    path.parent.mkdir(parents=True)
    path.write_text("export default mine")

    with pytest.raises(ValueError):
        hook_settings.install(OPENCODE)
    hook_settings.remove(OPENCODE)

    assert path.read_text() == "export default mine"


def test_plugin_starts_the_command_without_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "executable", '/my "folder"/python')
        hook_settings.install(OPENCODE)

    command = r'["/my \"folder\"/python", "-EP", "-m", "aftermath.hooks", "opencode"]'
    assert f"const COMMAND = {command};" in OPENCODE.hooks_path().read_text()


@needs_javascript
def test_agent_is_never_asked_twice_in_a_row(home: Path) -> None:
    hook_settings.install(OPENCODE)
    first, second = (
        tool("shell", {"command": "true"}, changes=str(home / name))
        for name in (".zshrc", ".profile")
    )

    assert len(play(OPENCODE, PROMPT, first, IDLE, second, IDLE)) == 1
    [message] = play(OPENCODE, IDLE)

    assert "~/.profile" in message["text"]
