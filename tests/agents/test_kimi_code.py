import json
import re
import shlex
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

from aftermath import hook_settings
from aftermath.agents.kimi_code import KIMI_CODE

CONFIG = '''\
default_model = "kimi" # my favourite

[[hooks]]
event = "Stop"
command = """
notify
"""

[providers.kimi]
type = "kimi"
'''


@pytest.fixture
def config(home: Path) -> Path:
    path = home / ".kimi-code/config.toml"
    path.parent.mkdir()
    return path


def send(config: Path, event: str, **details: Any) -> str:
    """Run the installed hook command the way Kimi Code does."""
    [hook] = [hook for hook in tomllib.loads(config.read_text())["hooks"] if hook["event"] == event]
    assert re.search(hook.get("matcher", ""), details.get("tool_name", ""))
    payload = {
        "hook_event_name": event,
        "session_id": "session_abc",
        "session_title": "Fix the login page",
        "client_type": "kimi_code_cli",
        "cwd": "/path/to/project",
        **details,
    }
    result = subprocess.run(
        shlex.split(hook["command"]), input=json.dumps(payload), capture_output=True, text=True
    )
    assert (result.returncode, result.stderr) == (0, "")
    return result.stdout


def test_agent_is_asked_to_clean_up(home: Path, config: Path) -> None:
    hook_settings.install(KIMI_CODE)
    assert send(config, "SessionStart", source="startup") == ""
    (home / ".zshrc").write_text("x")
    # Subagents share the session of the main agent.
    tool = {"tool_name": "Bash", "tool_input": {"command": "echo x > ~/.zshrc"}}
    assert send(config, "PostToolUse", agent_id="sub-1", **tool) == ""

    assert send(config, "Stop", agent_id="sub-1", stop_hook_active=False) == ""
    answer = json.loads(send(config, "Stop", agent_id="main", stop_hook_active=False))

    decision = answer["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    assert "~/.zshrc (mentioned in: echo x > ~/.zshrc)" in decision["permissionDecisionReason"]


def test_other_settings_keep_every_byte(config: Path) -> None:
    config.write_text(CONFIG)

    hook_settings.install(KIMI_CODE)
    installed = config.read_text()
    assert installed.startswith(CONFIG)
    assert len(tomllib.loads(installed)["hooks"]) == 5

    # Kimi Code and the user add settings below ours.
    config.write_text(installed + '\n# mine\n[[hooks]]\nevent = "Stop"\ncommand = "beep"')
    hook_settings.remove(KIMI_CODE)

    assert config.read_text() == CONFIG + '\n# mine\n[[hooks]]\nevent = "Stop"\ncommand = "beep"'


def test_windows_line_endings_stay(config: Path) -> None:
    old = CONFIG.replace("\n", "\r\n").encode()
    config.write_bytes(old)

    hook_settings.install(KIMI_CODE)
    assert config.read_bytes().startswith(old)
    # An editor may bring our lines into line with the others.
    config.write_bytes(config.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    hook_settings.remove(KIMI_CODE)

    assert config.read_bytes() == old


@pytest.mark.parametrize("event", ["PostToolUse", "PostToolUseFailure"])
def test_hooks_run_only_for_tools_that_may_change_something(config: Path, event: str) -> None:
    hook_settings.install(KIMI_CODE)
    [tools] = [
        hook["matcher"]
        for hook in tomllib.loads(config.read_text())["hooks"]
        if hook["event"] == event
    ]

    for tool in ("Bash", "Write", "Edit", "mcp__github__create_issue"):
        assert re.search(tools, tool)
    assert not re.search(tools, "Read")


@pytest.mark.parametrize(
    "text",
    ["hooks = []\n", "[[hooks]", 'hooks = [{command = "notify"}]', '[hooks]\ncommand = "notify"'],
)
def test_hooks_that_cannot_be_added_change_nothing(config: Path, text: str) -> None:
    config.write_text(text)

    with pytest.raises(ValueError):
        hook_settings.install(KIMI_CODE)

    assert config.read_text() == text


@pytest.mark.parametrize("change", ["other form", "copy in a string"])
def test_our_hooks_are_not_removed_if_other_text_would_change(config: Path, change: str) -> None:
    hook_settings.install(KIMI_CODE)
    text = config.read_text()
    if change == "other form":
        text = text.replace("[[hooks]]", "[[ hooks ]]", 1)
    else:
        text = f"note = '''{text}'''\n{text}"
    config.write_text(text)

    with pytest.raises(ValueError, match="by hand"):
        hook_settings.remove(KIMI_CODE)

    assert config.read_text() == text
