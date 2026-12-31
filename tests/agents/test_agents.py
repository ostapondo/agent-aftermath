"""What must be true for every agent. What is special about one is tested in its own file."""

import io
import json
import re
import shlex
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aftermath import hook_settings, hooks
from aftermath.agents import AGENTS
from aftermath.agents.agent import Agent, Event, Moment
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.agents.codex import CODEX
from aftermath.cli import app
from aftermath.collectors.files import watched
from aftermath.storage import Store

README = Path(__file__).parents[2] / "README.md"
every_agent = pytest.mark.parametrize("agent", AGENTS.values(), ids=AGENTS)


@every_agent
def test_installing_twice_changes_nothing_and_removing_leaves_nothing(agent: Agent) -> None:
    hook_settings.install(agent)
    installed = agent.hooks_path().read_text()
    assert "aftermath.hooks" in installed

    hook_settings.install(agent)
    assert agent.hooks_path().read_text() == installed

    hook_settings.remove(agent)
    if agent.hooks_path().exists():
        assert "aftermath" not in agent.hooks_path().read_text()


@every_agent
def test_removing_without_hooks_creates_nothing(agent: Agent) -> None:
    hook_settings.remove(agent)

    assert not agent.hooks_path().exists()


@every_agent
def test_old_hooks_are_replaced_after_python_has_moved(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Never undo() everything here: that would bring back the real home folder.
    with monkeypatch.context() as patch:
        patch.setattr(sys, "executable", "/old folder/python")
        hook_settings.install(agent)
    hook_settings.install(agent)

    assert "old folder" not in agent.hooks_path().read_text()


@every_agent
def test_hooks_file_is_watched(agent: Agent) -> None:
    path = agent.default_folder() / agent.hooks_file

    # A folder may be watched as a whole.
    assert any(path.is_relative_to(Path(name).expanduser()) for name in watched())


@every_agent
def test_readme_names_the_agent(agent: Agent) -> None:
    assert f"| {agent.name} |" in README.read_text()


@every_agent
def test_id_fits_into_a_command(agent: Agent) -> None:
    assert re.fullmatch(r"[a-z-]+", agent.id)


@pytest.mark.parametrize(
    "agent", [agent for agent in AGENTS.values() if agent.hooks_file.endswith(".json")]
)
def test_broken_hooks_file_is_not_overwritten(agent: Agent) -> None:
    path = agent.hooks_path()
    path.parent.mkdir(parents=True)
    path.write_text("{ broken")

    with pytest.raises(ValueError):
        hook_settings.install(agent)

    assert path.read_text() == "{ broken"


def test_file_that_becomes_empty_goes_to_the_trash() -> None:
    agent = Agent(
        id="x",
        name="X",
        folder="~/.x",
        watched=(),
        hooks_file="hooks/aftermath.json",
        events={},
        add_hooks=lambda text, events, command: command,
        remove_hooks=lambda text: "",
    )
    hook_settings.install(agent)
    command = agent.hooks_path().read_text()
    hook_settings.remove(agent)

    assert command.endswith(" -m aftermath.hooks x")
    assert not agent.hooks_path().exists()
    [trashed] = (Store().root / "trash").glob("*/aftermath.json")
    assert trashed.read_text() == command


def test_home_folder_in_the_variable_is_expanded(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", "~/moved")

    assert CODEX.current_folder() == home / "moved"


def test_variable_may_name_the_folder_around_the_settings(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = replace(CLAUDE_CODE, folder_variable="X_HOME", folder_in_variable=".x")
    monkeypatch.setenv("X_HOME", str(home / "moved"))

    assert agent.current_folder() == home / "moved/.x"


def test_folder_proves_nothing_when_a_program_is_needed(home: Path) -> None:
    (home / ".claude").mkdir()

    assert replace(CLAUDE_CODE, program="npm").is_installed()
    assert not replace(CLAUDE_CODE, program="no-such-program").is_installed()


@pytest.mark.parametrize("other", [None, "plugins/aftermath/mine", "plugins/aftermath/hooks/mine"])
def test_only_our_own_empty_folders_are_removed(other: str | None) -> None:
    agent = replace(
        CLAUDE_CODE, hooks_file="plugins/aftermath/hooks/hooks.json", remove_hooks=lambda text: ""
    )
    hook_settings.install(agent)
    if other:
        (agent.current_folder() / other).touch()

    hook_settings.remove(agent)

    assert not agent.hooks_path().exists()
    assert (agent.current_folder() / "plugins").is_dir()
    assert (agent.current_folder() / "plugins/aftermath").exists() == bool(other)
    assert not other or (agent.current_folder() / other).exists()


def test_line_endings_stay_the_same() -> None:
    agent = replace(CLAUDE_CODE, add_hooks=lambda text, events, command: text + command)
    agent.hooks_path().parent.mkdir()
    agent.hooks_path().write_bytes(b"a\r\nb\n")

    hook_settings.install(agent)

    assert agent.hooks_path().read_bytes().startswith(b"a\r\nb\n")


def test_unknown_event_is_ignored() -> None:
    result = subprocess.run(
        shlex.split(f"{shlex.quote(sys.executable)} -EP -m aftermath.hooks"),
        input='{"session_id": "abc", "hook_event_name": "Notification"}',
        capture_output=True,
        text=True,
    )

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("agent", [CLAUDE_CODE, CODEX])
def test_commands_of_the_first_agents_stay_the_same(agent: Agent) -> None:
    hook_settings.install(agent)

    [group] = json.loads(agent.hooks_path().read_text())["hooks"]["Stop"]
    assert group["hooks"][0]["command"] == f"{sys.executable} -EP -m aftermath.hooks"


def test_hooks_of_codex_stay_the_same() -> None:
    hook_settings.install(CODEX)

    hook = {"type": "command", "command": f"{sys.executable} -EP -m aftermath.hooks"}
    # Otherwise Codex would ask every user to approve the hooks again.
    assert json.loads(CODEX.hooks_path().read_text())["hooks"] == {
        "SessionStart": [{"hooks": [hook]}],
        "PreToolUse": [{"hooks": [hook], "matcher": "^(Bash|apply_patch|mcp__.*)$"}],
        "Stop": [{"hooks": [hook]}],
    }


def test_hooks_of_claude_code_have_enough_time_in_other_agents() -> None:
    hook_settings.install(CLAUDE_CODE)

    groups = json.loads(CLAUDE_CODE.hooks_path().read_text())["hooks"].values()
    assert all(group["hooks"][0]["timeout"] == 600 for [group] in groups)


@every_agent
def test_linked_settings_stay_a_link(agent: Agent, home: Path) -> None:
    link = agent.current_folder() / agent.hooks_file
    target = home / "dotfiles/hooks"
    target.parent.mkdir()
    link.parent.mkdir(parents=True)
    link.symlink_to(target)

    hook_settings.install(agent)

    assert link.is_symlink()
    assert "aftermath.hooks" in target.read_text()


def test_xdg_folder_is_used_and_watched(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = replace(CLAUDE_CODE, id="x", folder="~/.config/x", folder_variable="X_HOME")
    monkeypatch.setitem(AGENTS, "x", agent)
    assert agent.current_folder() == home / ".config/x"

    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "moved"))
    assert agent.current_folder() == home / "moved/x"
    assert f"{home}/moved/x/settings.json" in watched()
    assert CLAUDE_CODE.current_folder() == home / ".claude"

    monkeypatch.setenv("X_HOME", str(home / "own"))
    assert agent.current_folder() == home / "own"


def test_hook_with_an_id_uses_the_words_of_its_agent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], home: Path
) -> None:
    def read_event(payload: dict[str, str]) -> Event:
        moments: dict[str, Moment] = {"begin": "start", "work": "tool", "end": "stop"}
        return Event(moments[payload["when"]], payload["chat"])

    agent = replace(
        CLAUDE_CODE,
        id="x",
        read_event=read_event,
        ask=lambda _: print("clean up"),
        answer_to_tool="fine\n",
    )
    monkeypatch.setitem(AGENTS, "x", agent)
    monkeypatch.setattr(sys, "argv", ["aftermath.hooks", "x"])
    for when in ("begin", "work", "end"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"when": when, "chat": "abc"})))
        hooks.main()
        (home / ".zshrc").write_text("x")

    assert capsys.readouterr().out == "fine\nclean up\n"


def test_hooks_with_an_id_are_removed() -> None:
    agent = replace(CLAUDE_CODE, id="new-agent", id_in_command=True)
    hook_settings.install(agent)
    assert "aftermath.hooks new-agent" in agent.hooks_path().read_text()

    hook_settings.remove(agent)

    assert agent.hooks_path().read_text() == "{}\n"


def test_agent_with_a_shared_folder_is_found_by_its_own_folder(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = replace(CLAUDE_CODE, own_folder="~/.config/x-agent")
    agent.current_folder().mkdir()
    assert not agent.is_installed()

    (home / ".config/x-agent").mkdir(parents=True)
    assert agent.is_installed()

    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "moved"))
    assert not agent.is_installed()
    (home / "moved/x-agent").mkdir(parents=True)
    assert agent.is_installed()


@pytest.fixture
def follower(home: Path, monkeypatch: pytest.MonkeyPatch) -> Agent:
    """An agent that also runs the hooks of Claude Code."""
    agent = replace(
        CLAUDE_CODE,
        id="x",
        name="X",
        folder="~/.x",
        id_in_command=True,
        uses_hooks_of="claude-code",
        uses_them_if="[import] is on",
    )
    monkeypatch.setitem(AGENTS, "x", agent)
    (home / ".x").mkdir()
    return agent


def test_agent_has_hooks_of_its_own_only_without_those_it_uses(home: Path, follower: Agent) -> None:
    CliRunner().invoke(app, ["install-hooks"])
    assert hook_settings.are_installed(follower)

    (home / ".claude").mkdir()
    result = CliRunner().invoke(app, ["install-hooks"])

    assert "X uses the hooks of Claude Code, if [import] is on.\n" in result.output
    assert hook_settings.are_installed(CLAUDE_CODE)
    assert not hook_settings.are_installed(follower)


def test_agent_gets_hooks_if_those_it_uses_cannot_be_installed(home: Path, follower: Agent) -> None:
    (home / ".claude").mkdir()
    (home / ".claude/settings.json").write_text("{ aftermath.hooks")

    assert CliRunner().invoke(app, ["install-hooks"]).exit_code == 2
    assert hook_settings.are_installed(follower)


def test_hooks_count_even_if_they_could_not_be_updated(
    follower: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook_settings.install(CLAUDE_CODE)
    install = hook_settings.install

    def fail(agent: Agent) -> None:
        if agent is CLAUDE_CODE:
            raise PermissionError
        install(agent)

    monkeypatch.setattr(hook_settings, "install", fail)

    assert CliRunner().invoke(app, ["install-hooks"]).exit_code == 2
    assert not hook_settings.are_installed(follower)


@every_agent
def test_agent_comes_after_the_one_whose_hooks_it_uses(agent: Agent) -> None:
    order = list(AGENTS)
    if agent.uses_hooks_of:
        assert order.index(agent.uses_hooks_of) < order.index(agent.id)
        assert agent.uses_them_if


@every_agent
def test_readme_says_how_to_test_an_agent_that_nobody_has_tried(agent: Agent) -> None:
    [row] = [line for line in README.read_text().splitlines() if f"| {agent.name} |" in line]

    assert re.search(r"\| (yes|\[not yet\]\(https://\S+/issues/\d+\)) \|", row)
