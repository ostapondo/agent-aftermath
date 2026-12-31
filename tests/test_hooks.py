import json
import re
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from aftermath import hook_settings, hooks
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.agents.codex import CODEX
from aftermath.cli import app
from aftermath.collectors.files import describe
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
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    assert environment_file.read_text() == "export AFTERMATH_SESSION=abc-123\n"
    assert send(settings, "Stop") == ""

    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", tool_input={"command": "echo x > ~/.zshrc"})
    answer = json.loads(send(settings, "Stop", stop_hook_active=False))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: echo)" in answer["reason"]
    send(settings, "PostToolUse", tool_input={"command": "true"})
    assert send(settings, "Stop", stop_hook_active=False) == ""


def test_agent_is_never_asked_twice_in_a_row(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", tool_input={"command": "true"})

    assert send(settings, "Stop", stop_hook_active=True) == ""


def test_secrets_are_not_logged(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    send(settings, "PostToolUse", tool_input={"command": "API_KEY=hunter2 deploy"})

    logs = [path.read_text() for path in home.rglob("actions.jsonl")]
    assert len(logs) == 1
    assert "hunter2" not in logs[0]


def test_install_twice_and_remove_keep_other_settings(settings: Path) -> None:
    other = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}}
    settings.parent.mkdir()
    settings.write_text(json.dumps(other))

    hook_settings.install(CLAUDE_CODE)
    hook_settings.install(CLAUDE_CODE)
    assert len(json.loads(settings.read_text())["hooks"]["Stop"]) == 2

    hook_settings.remove(CLAUDE_CODE)
    assert json.loads(settings.read_text()) == other


@pytest.mark.parametrize("content", ["{ broken", "[]", '{"hooks": {"Stop": [1]}}'])
def test_broken_settings_are_left_alone(settings: Path, content: str) -> None:
    settings.parent.mkdir()
    settings.write_text(content)

    assert CliRunner().invoke(app, ["install-hooks"]).exit_code == 2
    assert settings.read_text() == content


@pytest.mark.parametrize("content", ["// mine\n{}", '{"model": "x" /* mine */}'])
def test_comments_are_kept_and_named_as_the_reason(settings: Path, content: str) -> None:
    settings.parent.mkdir()
    settings.write_text(content)

    result = CliRunner().invoke(app, ["install-hooks"])

    assert result.exit_code == 2
    assert "comments" in result.output
    assert settings.read_text() == content


def test_switches_next_to_the_hooks_are_kept(settings: Path) -> None:
    switches = {"hooks": {"hooksDisabled": True, "disabled": ["my-hooks"], "Stop": []}}
    settings.parent.mkdir()
    settings.write_text(json.dumps(switches))

    hook_settings.remove(CLAUDE_CODE)
    assert settings.read_text() == json.dumps(switches)

    hook_settings.install(CLAUDE_CODE)
    installed = json.loads(settings.read_text())["hooks"]
    assert (installed["hooksDisabled"], installed["disabled"]) == (True, ["my-hooks"])
    assert len(installed["Stop"]) == 1


def test_settings_without_our_hooks_are_not_rewritten(settings: Path) -> None:
    settings.parent.mkdir()
    settings.write_text('{"model":"opus"}')

    hook_settings.remove(CLAUDE_CODE)

    assert settings.read_text() == '{"model":"opus"}'


def test_project_files_are_never_imported(
    settings: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "shlex.py").write_text("raise SystemExit('the project took over the hook')")
    monkeypatch.chdir(tmp_path)
    hook_settings.install(CLAUDE_CODE)

    send(settings, "SessionStart")


def test_user_hook_in_our_group_survives(settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    data = json.loads(settings.read_text())
    mine = {"type": "command", "command": "notify"}
    data["hooks"]["Stop"][0]["hooks"].append(mine)
    settings.write_text(json.dumps(data))

    hook_settings.remove(CLAUDE_CODE)

    assert json.loads(settings.read_text()) == {"hooks": {"Stop": [{"hooks": [mine]}]}}


def test_agent_is_not_asked_about_the_work_of_another_agent(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart", "first")
    send(settings, "SessionStart", "second")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", "first", tool_input={"command": "echo x > ~/.zshrc"})
    send(settings, "PostToolUse", "second", tool_input={"command": "true"})

    assert send(settings, "Stop", "second") == ""
    assert "~/.zshrc" in send(settings, "Stop", "first")
    # What both of them changed concerns both.
    send(settings, "PostToolUse", "second", tool_input={"command": "echo y > ~/.zshrc"})
    assert "~/.zshrc" in send(settings, "Stop", "second")


def test_diff_is_current_while_the_agent_still_works(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    send(settings, "PostToolUse", tool_input={"command": "true"})
    send(settings, "Stop")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", tool_input={"command": "echo x > ~/.zshrc"})

    assert "~/.zshrc" in CliRunner().invoke(app, ["diff"]).output


def test_older_or_read_only_work_of_others_does_not_hide_a_change(
    home: Path, settings: Path
) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart", "first")
    send(settings, "PostToolUse", "first", tool_input={"command": "cat ~/.zshrc"})
    send(settings, "SessionStart", "second")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", "second", tool_input={"command": "./setup.sh"})

    assert "~/.zshrc" in send(settings, "Stop", "second")


def test_outer_session_answers_for_the_inner_one(
    home: Path, settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook_settings.install(CLAUDE_CODE)
    CliRunner().invoke(app, ["snap"])
    outer = Store().sessions()[0].id
    monkeypatch.setenv("AFTERMATH_SESSION", outer)
    send(settings, "SessionStart", "inner")
    (home / ".zshrc").write_text("x")
    send(settings, "PostToolUse", "inner", tool_input={"command": "echo x > ~/.zshrc"})

    result = CliRunner().invoke(app, ["check", outer])

    assert result.exit_code == 1
    assert "~/.zshrc" in result.output


def test_agent_can_name_the_outer_session(
    home: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    environment_file = home / "environment"
    hooks.on_session_start(store.session("first"), store)
    hooks.on_session_start(store.session("second"), store, "first")
    monkeypatch.setenv("CLAUDE_ENV_FILE", str(environment_file))
    hooks.on_session_start(store.session("third"), store, "second")

    assert store.session("third").is_inside("first")
    # Processes of the inner session belong to the outer ones too.
    assert environment_file.read_text() == "export AFTERMATH_SESSION=first/second/third\n"


def test_later_work_of_an_inner_session_is_news(
    home: Path, settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart", "outer")
    with monkeypatch.context() as patch:
        patch.setenv("AFTERMATH_SESSION", "outer")
        send(settings, "SessionStart", "inner")
    for content in ("x", "y"):
        (home / ".zshrc").write_text(content)
        command = {"command": f"echo {content} > ~/.zshrc"}
        send(settings, "PostToolUse", "inner", tool_input=command)
        assert "~/.zshrc" in CliRunner().invoke(app, ["diff", "outer"]).output

        assert "~/.zshrc (mentioned in: echo)" in send(settings, "Stop", "outer")
        after = Store().session("outer").snapshot("after")
        assert after
        assert after.sources["files"]["~/.zshrc"] == describe(home / ".zshrc", Store())

    (home / ".zshrc").write_text("z")
    send(settings, "PostToolUse", "outer", tool_input={"command": "echo z > ~/.zshrc"})
    assert "~/.zshrc (mentioned in: echo)" in send(settings, "Stop", "outer")


def test_inner_session_that_goes_its_own_way_hides_nothing(
    home: Path, settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart", "inner")
    send(settings, "PostToolUse", "inner", tool_input={"command": "echo old > ~/.bashrc"})
    send(settings, "SessionStart", "outer")
    with monkeypatch.context() as patch:
        patch.setenv("AFTERMATH_SESSION", "outer")
        send(settings, "SessionStart", "inner")
    (home / ".bashrc").write_text("x")
    assert "echo old" not in send(settings, "Stop", "outer")
    send(settings, "PostToolUse", "inner", tool_input={"command": "true"})
    send(settings, "Stop", "outer")

    send(settings, "SessionStart", "inner")  # Resumed on its own.
    (home / ".npmrc").write_text("x")
    send(settings, "PostToolUse", "outer", tool_input={"command": "echo x > ~/.npmrc"})
    assert "~/.npmrc" in send(settings, "Stop", "outer")

    assert "~/.npmrc" in CliRunner().invoke(app, ["diff", "outer"]).output


def test_similar_user_hook_survives(settings: Path) -> None:
    mine = {"hooks": {"Stop": [{"hooks": [{"command": "python check_aftermath.hooks.py"}]}]}}
    settings.parent.mkdir()
    settings.write_text(json.dumps(mine))

    hook_settings.install(CLAUDE_CODE)
    hook_settings.remove(CLAUDE_CODE)

    assert json.loads(settings.read_text()) == mine


def test_codex_is_asked_to_clean_up(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(CODEX)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    lines = ("*** Add File: ~/.zshrc", "+*** End Patch", "+PIN 1234", "*** End Patch")
    patch = "\n".join(("*** Begin Patch", *lines))
    send(settings, "PreToolUse", tool_input={"command": f"apply_patch <<'EOF'\n{patch}\nEOF"})
    send(settings, "PreToolUse", tool_name="apply_patch", tool_input={"command": patch})

    answer = json.loads(send(settings, "Stop", stop_hook_active=False))

    assert answer["decision"] == "block"
    assert "~/.zshrc (mentioned in: apply_patch)" in answer["reason"]
    assert all("PIN" not in log.read_text() for log in home.rglob("actions.jsonl"))


def test_hooks_are_installed_for_the_agents_found(home: Path) -> None:
    runner = CliRunner()
    assert runner.invoke(app, ["install-hooks"]).exit_code == 2

    (home / ".codex").mkdir()
    assert "/hooks" in runner.invoke(app, ["install-hooks"]).output
    assert not (home / ".claude").exists()

    assert runner.invoke(app, ["remove-hooks"]).exit_code == 0
    assert json.loads((home / ".codex/hooks.json").read_text()) == {}


def test_reinstalling_does_not_move_other_hooks(settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    data = json.loads(settings.read_text())
    data["hooks"]["Stop"] += [{"hooks": [{"command": "notify"}]}, {"matcher": "x"}]
    settings.write_text(json.dumps(data))

    hook_settings.install(CLAUDE_CODE)
    assert json.loads(settings.read_text()) == data

    hook_settings.remove(CLAUDE_CODE)
    assert json.loads(settings.read_text())["hooks"] == {"Stop": data["hooks"]["Stop"][1:]}


def test_broken_settings_of_one_agent_do_not_stop_the_other(home: Path) -> None:
    for folder in (".claude", ".codex"):
        (home / folder).mkdir()
    runner = CliRunner()
    runner.invoke(app, ["install-hooks"])
    with (home / ".claude/settings.json").open("a") as file:
        file.write("// comment")

    assert runner.invoke(app, ["remove-hooks"]).exit_code == 2
    assert json.loads((home / ".codex/hooks.json").read_text()) == {}


def test_settings_with_comments_but_without_our_hooks_are_no_problem(settings: Path) -> None:
    settings.parent.mkdir()
    settings.write_text("// comment")

    assert CliRunner().invoke(app, ["remove-hooks"]).exit_code == 0
    assert settings.read_text() == "// comment"


def test_codex_is_checked_after_every_task(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(CODEX)
    send(settings, "SessionStart")
    assert send(settings, "Stop", stop_hook_active=False) == ""

    # No tool hook runs here, as when a command of the last task is still working.
    (home / ".zshrc").write_text("x")
    assert "~/.zshrc" in send(settings, "Stop", stop_hook_active=False)
    assert send(settings, "Stop", stop_hook_active=True) == ""
    assert send(settings, "Stop", stop_hook_active=False) == ""

    (home / ".npmrc").write_text("x")
    answer = send(settings, "Stop", stop_hook_active=False)
    assert "~/.npmrc" in answer
    assert "~/.zshrc" not in answer


def test_mcp_tools_leave_only_paths(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(CODEX)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    edits = [{"filePath": f"{home}/.zshrc", "file_text": "/private 1234", "source": "// 1234"}]
    send(settings, "PreToolUse", tool_name="mcp__files__edit", tool_input={"edits": edits})
    for content in ("/* 1234 */", "/1234 secret", "~/no/such/1234", "/a\x001234", "../1234"):
        send(settings, "PreToolUse", tool_name="mcp__x__y", tool_input={"file": content})
    send(settings, "PreToolUse", tool_name="mcp__other__ping", tool_input=None)

    assert "~/.zshrc (mentioned in: " in send(settings, "Stop", stop_hook_active=False)
    logs = [log.read_text() for log in home.rglob("actions.jsonl")]
    assert len(logs) == 1
    assert "1234" not in logs[0].partition(", ")[2]


def test_parallel_sessions_do_not_claim_an_unmarked_server(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A real server without a mark would also be found by the tests that run at the same time.
    found: dict[str, Any] = {}
    monkeypatch.setattr("aftermath.collectors.processes.collect", lambda *_, **__: dict(found))
    sessions = [store.session("first"), store.session("second")]
    for session in sessions:
        hooks.on_session_start(session, store)
    found["7@1"] = {
        "pid": 7,
        "command": "node server.js",
        "ports": [3000],
        "started_at": time.time(),
        "from_agent": False,
    }

    for session in sessions:
        answer = hooks.on_stop(session, store, already_asked=False)
        assert answer is not None
        assert answer.startswith("It is not known who started these.")
        assert "node server.js :3000 (pid 7)" in answer


def test_change_that_the_agent_brings_back_is_reported_again(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(CODEX)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    assert "~/.zshrc" in send(settings, "Stop", stop_hook_active=False)
    (home / ".zshrc").unlink()
    assert send(settings, "Stop", stop_hook_active=True) == ""

    # An app may create and delete the same file again and again.
    (home / ".zshrc").write_text("x")
    assert send(settings, "Stop", stop_hook_active=False) == ""

    send(settings, "PreToolUse", tool_input={"command": "echo x > ~/.zshrc"})
    assert send(settings, "Stop", stop_hook_active=True) == ""
    assert "~/.zshrc" in send(settings, "Stop", stop_hook_active=False)


def test_docker_started_during_the_session_is_reported_once(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(CODEX)
    error = home / "fake/docker-error"
    error.write_text("Cannot connect to the Docker daemon at unix:///var/run/docker.sock.")
    send(settings, "SessionStart")
    error.unlink()

    assert "docker" in send(settings, "Stop", stop_hook_active=False)
    assert send(settings, "Stop", stop_hook_active=True) == ""
    assert send(settings, "Stop", stop_hook_active=False) == ""


def test_another_version_of_a_known_package_is_reported(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(CODEX)
    send(settings, "SessionStart")
    for version in ("1.0.0", "2.0.0"):
        packages = {"dependencies": {"eslint": {"version": version}}}
        (home / "fake/npm").write_text(json.dumps(packages))
        send(settings, "PreToolUse", tool_input={"command": f"npm i -g eslint@{version}"})
        assert version in send(settings, "Stop", stop_hook_active=False)


def test_reading_or_rewriting_a_known_file_is_no_news(home: Path) -> None:
    settings = home / ".codex/hooks.json"
    hook_settings.install(CODEX)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    assert "~/.zshrc" in send(settings, "Stop", stop_hook_active=False)

    send(settings, "PreToolUse", tool_input={"command": "cat ~/.zshrc"})
    assert send(settings, "Stop", stop_hook_active=False) == ""
    (home / ".zshrc").write_text("an app wrote this")
    assert send(settings, "Stop", stop_hook_active=False) == ""

    (home / ".zshrc").write_text("y")
    send(settings, "PreToolUse", tool_input={"command": "echo y > ~/.zshrc"})
    assert "~/.zshrc" in send(settings, "Stop", stop_hook_active=False)


def test_undo_keeps_what_the_user_wrote_after_the_task(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    send(settings, "PostToolUse", tool_input={"command": "true"})
    send(settings, "Stop")
    (home / ".zshrc").write_text("mine")
    send(settings, "Stop")

    CliRunner().invoke(app, ["undo", "abc-123", "--yes"])

    assert (home / ".zshrc").read_text() == "mine"


def test_reading_with_an_mcp_tool_is_no_evidence(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    path = {"path": f"{home}/.zshrc"}
    send(settings, "PostToolUse", tool_name="mcp__my_fs__read_file", tool_input=path)
    assert Store().session("abc-123").actions() == []

    command = {"command": ["sed", {"content": "PIN 1234"}, "x"]}
    send(settings, "PostToolUse", tool_name="mcp__fs__searchAndReplace", tool_input=command)
    move = {"source": f"{home}/secret", "destination": f"{home}/.zshrc"}
    send(settings, "PostToolUse", tool_name="mcp__my_fs__move_file", tool_input=move)
    first, second = Store().session("abc-123").actions()
    assert (first.label, second.label) == ("sed", "mcp__my_fs__move_file")
    assert not first.mentions("PIN")
    assert second.mentions("~/.zshrc")


@pytest.mark.parametrize(
    ("tool", "is_evidence"),
    [
        ("mcp_my_fs_read_file", False),
        ("mcp_my_fs_write_file", True),
        ("mcp_my_fs_search_and_replace", True),
        ("mcp__my_fs__mark_read", True),
    ],
)
def test_mcp_tools_with_single_underscores(
    home: Path, settings: Path, tool: str, is_evidence: bool
) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    send(settings, "PostToolUse", tool_name=tool, tool_input={"path": f"{home}/.zshrc"})

    assert bool(Store().session("abc-123").actions()) == is_evidence


@pytest.mark.parametrize("events", [CLAUDE_CODE.events, CODEX.events])
def test_hooks_run_for_mcp_tools(events: dict[str, str | None]) -> None:
    assert "PostToolUseFailure" in CLAUDE_CODE.events
    for matcher in filter(None, events.values()):
        assert re.search(matcher, "mcp__files__edit")
        assert re.search(matcher, "Bash")
        assert not re.search(matcher, "TodoWrite")


def test_unknown_session_is_left_alone(settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)

    assert send(settings, "Stop") == ""


def test_diff_shows_the_state_at_the_end_of_the_task(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    for name in (".zshrc", ".npmrc"):
        (home / name).write_text("x")
        send(settings, "PostToolUse", tool_input={"command": f"echo x > ~/{name}"})
        send(settings, "Stop")
    (home / ".npmrc").unlink()

    assert "~/.npmrc" in CliRunner().invoke(app, ["diff"]).output


def test_known_package_is_no_news_after_its_source_was_broken(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    packages = '{"dependencies": {"eslint": {"version": "9.0.0"}}}'
    for output in (packages, "broken"):
        (home / "fake/npm").write_text(output)
        assert "npm" in send(settings, "Stop")
    (home / "fake/npm").write_text(packages)
    send(settings, "PostToolUse", tool_input={"command": "eslint ."})

    assert send(settings, "Stop") == ""


def test_settings_keep_their_permissions_and_letters(settings: Path) -> None:
    settings.parent.mkdir()
    settings.write_text('{"name": "Їжак"}')
    settings.chmod(0o644)

    hook_settings.install(CLAUDE_CODE)

    assert settings.stat().st_mode & 0o777 == 0o644
    assert '\n  "name": "Їжак"' in settings.read_text()


def test_resumed_session_keeps_its_starting_point(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "SessionStart")
    (home / ".zshrc").write_text("x")
    send(settings, "SessionStart")

    assert "~/.zshrc" in send(settings, "Stop")


def test_only_useful_actions_of_known_sessions_are_logged(home: Path, settings: Path) -> None:
    hook_settings.install(CLAUDE_CODE)
    send(settings, "PostToolUse", tool_input={"command": "true"})
    assert not (Store().root / "sessions").exists()

    send(settings, "SessionStart")
    for tool_input in (
        {"content": f"{home}/.zshrc"},
        {"command": 5, "path": 5},
        {},
    ):
        send(settings, "PostToolUse", tool_input=tool_input)
    assert Store().session("abc-123").actions() == []

    send(settings, "PostToolUseFailure", tool_input={"command": "make"})
    assert [action.label for action in Store().session("abc-123").actions()] == ["make"]
