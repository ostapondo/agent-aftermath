import json
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from aftermath import hook_settings
from aftermath.cli import app
from aftermath.storage import Store


@pytest.fixture
def settings(home: Path) -> Path:
    return home / ".claude/settings.json"


def send(settings: Path, event: str, session_id: str = "abc-123", **details: Any) -> str:
    """Run the installed hook command the way Claude Code does."""
    [group] = json.loads(settings.read_text())["hooks"][event]
    payload = {"session_id": session_id, "hook_event_name": event, **details}
    result = subprocess.run(
        shlex.split(group["hooks"][0]["command"]),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_agent_is_asked_once_to_clean_up(
    home: Path, settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    environment_file = home / "environment"
    monkeypatch.setenv("CLAUDE_ENV_FILE", str(environment_file))
    hook_settings.install(settings)
    send(settings, "SessionStart")
    assert environment_file.read_text() == "export AFTERMATH_SESSION=abc-123\n"
    assert send(settings, "Stop") == ""

    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", tool_input={"command": "echo x > ~/.zshrc"})
    answer = json.loads(send(settings, "Stop", stop_hook_active=False))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: echo x > ~/.zshrc)" in answer["reason"]
    send(settings, "PostToolUse", tool_input={"command": "true"})
    assert send(settings, "Stop", stop_hook_active=False) == ""


def test_agent_is_never_asked_twice_in_a_row(home: Path, settings: Path) -> None:
    hook_settings.install(settings)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", tool_input={"command": "true"})

    assert send(settings, "Stop", stop_hook_active=True) == ""


def test_secrets_are_not_logged(home: Path, settings: Path) -> None:
    hook_settings.install(settings)
    send(settings, "SessionStart")
    send(settings, "PostToolUse", tool_input={"command": "API_KEY=hunter2 deploy"})

    logs = [path.read_text() for path in home.rglob("actions.jsonl")]
    assert len(logs) == 1
    assert "hunter2" not in logs[0]


def test_install_twice_and_remove_keep_other_settings(settings: Path) -> None:
    other = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}}
    settings.parent.mkdir()
    settings.write_text(json.dumps(other))

    hook_settings.install(settings)
    hook_settings.install(settings)
    assert len(json.loads(settings.read_text())["hooks"]["Stop"]) == 2

    hook_settings.remove(settings)
    assert json.loads(settings.read_text()) == other


@pytest.mark.parametrize("content", ["{ broken", "[]", '{"hooks": {"Stop": [1]}}'])
def test_broken_settings_are_left_alone(settings: Path, content: str) -> None:
    settings.parent.mkdir()
    settings.write_text(content)

    assert CliRunner().invoke(app, ["install-hooks"]).exit_code == 2
    assert settings.read_text() == content


def test_project_files_are_never_imported(
    settings: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "shlex.py").write_text("raise SystemExit('the project took over the hook')")
    monkeypatch.chdir(tmp_path)
    hook_settings.install(settings)

    send(settings, "SessionStart")


def test_user_hook_in_our_group_survives(settings: Path) -> None:
    hook_settings.install(settings)
    data = json.loads(settings.read_text())
    mine = {"type": "command", "command": "notify"}
    data["hooks"]["Stop"][0]["hooks"].append(mine)
    settings.write_text(json.dumps(data))

    hook_settings.remove(settings)

    assert json.loads(settings.read_text()) == {"hooks": {"Stop": [{"hooks": [mine]}]}}


def test_agent_is_not_asked_about_the_work_of_another_agent(home: Path, settings: Path) -> None:
    hook_settings.install(settings)
    send(settings, "SessionStart", "first")
    send(settings, "SessionStart", "second")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", "first", tool_input={"command": "echo x > ~/.zshrc"})
    send(settings, "PostToolUse", "second", tool_input={"command": "true"})

    assert send(settings, "Stop", "second") == ""
    assert "~/.zshrc" in send(settings, "Stop", "first")


def test_diff_is_current_while_the_agent_still_works(home: Path, settings: Path) -> None:
    hook_settings.install(settings)
    send(settings, "SessionStart")
    send(settings, "PostToolUse", tool_input={"command": "true"})
    send(settings, "Stop")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", tool_input={"command": "echo x > ~/.zshrc"})

    assert "~/.zshrc" in CliRunner().invoke(app, ["diff"]).output


def test_older_or_read_only_work_of_others_does_not_hide_a_change(
    home: Path, settings: Path
) -> None:
    hook_settings.install(settings)
    send(settings, "SessionStart", "first")
    send(settings, "PostToolUse", "first", tool_input={"command": "cat ~/.zshrc"})
    send(settings, "SessionStart", "second")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", "second", tool_input={"command": "./setup.sh"})

    assert "~/.zshrc" in send(settings, "Stop", "second")


def test_outer_session_answers_for_the_inner_one(
    home: Path, settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook_settings.install(settings)
    CliRunner().invoke(app, ["snap"])
    outer = Store().sessions()[0].id
    monkeypatch.setenv("AFTERMATH_SESSION", outer)
    send(settings, "SessionStart", "inner")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", "inner", tool_input={"command": "echo x > ~/.zshrc"})

    result = CliRunner().invoke(app, ["check", outer])

    assert result.exit_code == 1
    assert "~/.zshrc" in result.output


def test_similar_user_hook_survives(settings: Path) -> None:
    mine = {"hooks": {"Stop": [{"hooks": [{"command": "python check_aftermath.hooks.py"}]}]}}
    settings.parent.mkdir()
    settings.write_text(json.dumps(mine))

    hook_settings.install(settings)
    hook_settings.remove(settings)

    assert json.loads(settings.read_text()) == mine


def test_codex_is_asked_to_clean_up(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(settings, hook_settings.CODEX_EVENTS)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    patch = "*** Begin Patch\n*** Add File: ~/.zshrc\n+PIN 1234\n*** End Patch"
    send(settings, "PreToolUse", tool_input={"command": f"apply_patch <<'EOF'\n{patch}\nEOF"})
    send(settings, "PreToolUse", tool_name="apply_patch", tool_input={"command": patch})

    answer = json.loads(send(settings, "Stop", stop_hook_active=False))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: ~/.zshrc)" in answer["reason"]
    assert all("1234" not in log.read_text() for log in home.rglob("actions.jsonl"))


def test_hooks_are_installed_for_the_agents_found(home: Path) -> None:
    runner = CliRunner()
    assert runner.invoke(app, ["install-hooks"]).exit_code == 2

    (home / ".codex").mkdir()
    assert "/hooks" in runner.invoke(app, ["install-hooks"]).output
    assert not (home / ".claude").exists()

    assert runner.invoke(app, ["remove-hooks"]).exit_code == 0
    assert json.loads((home / ".codex/hooks.json").read_text()) == {}


def test_reinstalling_does_not_move_other_hooks(settings: Path) -> None:
    hook_settings.install(settings)
    data = json.loads(settings.read_text())
    data["hooks"]["Stop"] += [{"hooks": [{"command": "notify"}]}, {"matcher": "x"}]
    settings.write_text(json.dumps(data))

    hook_settings.install(settings)
    assert json.loads(settings.read_text()) == data

    hook_settings.remove(settings)
    assert json.loads(settings.read_text())["hooks"] == {"Stop": data["hooks"]["Stop"][1:]}


def test_broken_settings_of_one_agent_do_not_stop_the_other(home: Path) -> None:
    for folder in (".claude", ".codex"):
        (home / folder).mkdir()
    runner = CliRunner()
    runner.invoke(app, ["install-hooks"])
    (home / ".claude/settings.json").write_text("// comment")

    assert runner.invoke(app, ["remove-hooks"]).exit_code == 2
    assert json.loads((home / ".codex/hooks.json").read_text()) == {}
