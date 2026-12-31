import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import psutil
import pytest

from aftermath.agents import AGENTS
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.collectors import files, processes, take_snapshot
from aftermath.compare import unreadable_sources
from aftermath.models import Item, Snapshot
from aftermath.storage import Store


def test_file_is_backed_up(home: Path, store: Store) -> None:
    (home / ".zshrc").write_text("alias ll='ls -l'\n")

    item = files.collect(store)["~/.zshrc"]

    assert store.backup(item["sha256"]) == b"alias ll='ls -l'\n"


@pytest.mark.parametrize(
    ("name", "content"),
    [
        (".npmrc", "registry=x"),
        (".zshrc", "export OPENAI_API_KEY=abc"),
        (".bashrc", "sk-" + "a" * 30),
    ],
)
def test_secret_file_is_never_stored(home: Path, store: Store, name: str, content: str) -> None:
    (home / name).write_text(content)

    item = files.collect(store)[f"~/{name}"]

    assert item["secret"] and not item["backup"]
    assert not (store.root / "backups").exists()


def test_edit_through_a_symlink_is_noticed(home: Path, store: Store) -> None:
    (home / "dotfiles").write_text("one")
    (home / ".zshrc").symlink_to(home / "dotfiles")
    before = files.collect(store)["~/.zshrc"]
    (home / "dotfiles").write_text("two")

    assert files.collect(store)["~/.zshrc"]["sha256"] != before["sha256"]


def test_files_behind_a_folder_link_are_tracked(home: Path, store: Store) -> None:
    (home / "dotfiles").mkdir()
    (home / "dotfiles/init.lua").write_text("x")
    (home / "dotfiles/loop").symlink_to(home / "dotfiles")
    (home / ".config").mkdir()
    (home / ".config/nvim").symlink_to(home / "dotfiles")

    items = files.collect(store)

    assert items["~/.config/nvim"] == {"link": str(home / "dotfiles")}
    assert "~/.config/nvim/loop" in items
    assert "~/.config/nvim/loop/init.lua" not in items
    assert "sha256" in items["~/.config/nvim/init.lua"]


def test_stored_data_is_private(home: Path, store: Store) -> None:
    (home / ".zshrc").write_text("x")
    files.collect(store)
    store.session("x").save("before", {})

    for path in (store.root, *store.root.rglob("*")):
        assert path.stat().st_mode & 0o077 == 0, path


def test_packages_are_listed(home: Path, store: Store) -> None:
    (home / "fake/brew--formula").write_text("ripgrep 14.1.0\n")
    (home / "fake/npm").write_text('{"dependencies": {"eslint": {"version": "9.0.0"}}}')
    (home / "fake/pnpm").write_text(
        '[{"path": "/pnpm/global/v10", "private": true, "dependencies": {'
        '"demo-one": {"from": "demo-one", "version": "1.2.3", "path": "..."}}}, '
        '{"path": "/pnpm/global/v11", "private": true, "dependencies": {'
        '"@demo/two": {"from": "@demo/two", "version": "2.0.0", "path": "..."}}}]'
    )
    (home / "fake/brew--cask").write_text("firefox 130.0 131.0\n")
    (home / "fake/pipx").write_text("black 25.1.0\n")
    (home / "fake/uv").write_text("ruff v0.9.0\n- ruff\n- two words\n\n")
    (home / "fake/cargo").write_text(
        "demo-tools v1.2.0-rc.1 (/tmp/demo tools):\n    demo\n    second\n"
        "\nripgrep v14.1.0:\n    rg\n"
    )

    sources = take_snapshot(store, "test").sources

    assert sources["brew"] == {"ripgrep": {"version": "14.1.0"}}
    assert sources["brew cask"] == {"firefox": {"version": "130.0 131.0"}}
    assert sources["pipx"] == {"black": {"version": "25.1.0"}}
    assert sources["npm"] == {"eslint": {"version": "9.0.0"}}
    assert sources["pnpm"] == {
        "demo-one": {"version": "1.2.3"},
        "@demo/two": {"version": "2.0.0"},
    }
    assert sources["uv"] == {"ruff": {"version": "v0.9.0"}}
    assert sources["cargo"] == {
        "demo-tools": {"version": "v1.2.0-rc.1"},
        "ripgrep": {"version": "v14.1.0"},
    }


def test_no_global_pnpm_packages(home: Path, store: Store) -> None:
    (home / "fake/pnpm").write_text(
        '[{"path": "/pnpm/global/v11", "private": true, "dependencies": {}}]'
    )

    assert take_snapshot(store, "test").sources["pnpm"] == {}


@pytest.mark.parametrize("output", ["not json", "{}", "[null]"])
def test_invalid_pnpm_output_is_reported(home: Path, store: Store, output: str) -> None:
    (home / "fake/pnpm").write_text(output)

    snapshot = take_snapshot(store, "test")

    assert "pnpm" in snapshot.unavailable
    assert "pnpm" not in snapshot.sources


def test_invalid_cargo_output_is_reported(home: Path, store: Store) -> None:
    (home / "fake/cargo").write_text("unexpected output\n")

    snapshot = take_snapshot(store, "test")

    assert "cargo" in snapshot.unavailable
    assert "cargo" not in snapshot.sources


def test_broken_source_is_reported_not_treated_as_empty(home: Path, store: Store) -> None:
    (home / "fake/npm").write_text("not json")

    snapshot = take_snapshot(store, "test")

    assert "npm" in snapshot.unavailable
    assert "npm" not in snapshot.sources


@pytest.mark.parametrize("output", ['{"error": {"code": "EACCES"}}', "null", "1"])
def test_npm_error_is_not_an_empty_list(home: Path, store: Store, output: str) -> None:
    (home / "fake/npm").write_text(output)

    assert "npm" in take_snapshot(store, "test").unavailable


def test_folder_that_npm_has_not_created_yet_is_empty(home: Path, store: Store) -> None:
    error = f"ENOENT: no such file or directory, lstat '{home}/%s'"
    npm = home / "fake/npm"

    npm.write_text(json.dumps({"error": {"code": "ENOENT", "summary": error % "none"}}))
    assert take_snapshot(store, "test").sources["npm"] == {}

    npm.write_text(json.dumps({"error": {"code": "ENOENT", "summary": error % "fake"}}))
    assert "npm" in take_snapshot(store, "test").unavailable


def test_new_ssh_key_is_reported_but_not_stored(home: Path, store: Store) -> None:
    (home / ".ssh").mkdir()
    for name in ("known_hosts", "deploy.pub"):
        (home / ".ssh" / name).write_text("x")
    (home / ".ssh/deploy").write_text("-----BEGIN OPENSSH PRIVATE KEY-----")

    items = files.collect(store)

    assert items.keys() == {"~/.ssh/deploy", "~/.ssh/deploy.pub"}
    assert not items["~/.ssh/deploy"]["backup"]


# http.server looks up the name of the computer first, which takes many seconds on some of them.
_SERVER = "import socket, time; server = socket.create_server(('127.0.0.1', 0)); time.sleep(60)"


def wait_for_port(process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        # For a moment, the port is taken but nobody listens on it yet.
        connections = psutil.Process(process.pid).net_connections("tcp")
        if any(connection.status == psutil.CONN_LISTEN for connection in connections):
            return
        time.sleep(0.05)
    raise TimeoutError("the test server did not start")


def test_process_belongs_only_to_the_session_that_started_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOGNAME", "somebody-else")  # As after `sudo` or in a container.
    server = subprocess.Popen(
        [sys.executable, "-c", _SERVER],
        env={**os.environ, "AFTERMATH_SESSION": "outer/mine"},
        stderr=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )
    try:
        wait_for_port(server)
        mine = {item["pid"]: item for item in processes.collect("mine").values()}
        outer = {item["pid"]: item for item in processes.collect("outer").values()}
        inside = {i["pid"] for i in processes.collect("new", outer_ids=["outer", "mine"]).values()}
        beside = {i["pid"] for i in processes.collect("new", outer_ids=["outer"]).values()}
        other = {item["pid"]: item for item in processes.collect("other").values()}
    finally:
        server.kill()
        server.wait()

    assert mine[server.pid]["from_agent"]
    assert mine[server.pid]["ports"]
    assert outer[server.pid]["from_agent"]
    assert server.pid in inside
    assert server.pid not in beside
    assert server.pid not in other


def test_systemd_unit_is_tracked(home: Path, store: Store) -> None:
    unit = home / ".config/systemd/user/sync.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]")

    assert "~/.config/systemd/user/sync.service" in files.collect(store)


def test_custom_codex_folder_is_tracked(
    home: Path, tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path.resolve() / "codex"
    folder.mkdir()
    (folder / "config.toml").write_text("x")
    (home / ".codex").mkdir()
    (home / ".codex/config.toml").write_text("x")
    monkeypatch.setenv("CODEX_HOME", str(folder))
    before = take_snapshot(store, "test")
    monkeypatch.delenv("CODEX_HOME")  # The check may run in another terminal.
    after = take_snapshot(store, "test", before)

    assert {f"{folder}/config.toml", "~/.codex/config.toml"} <= before.sources["files"].keys()
    assert after.sources["files"] == before.sources["files"]


def test_process_that_ends_while_it_is_read_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_: psutil.Process) -> None:
        raise SystemError("returned a result with an exception set")

    monkeypatch.setattr(psutil.Process, "environ", fail)
    monkeypatch.setattr(psutil.Process, "net_connections", lambda *_: fail(psutil.Process()))

    assert processes.collect("mine") == {}


def test_newly_supported_agent_does_not_add_files_to_an_open_session(
    home: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / ".new").mkdir()
    (home / ".new/settings.json").write_text("mine")
    before = take_snapshot(store, "test")
    agent = replace(CLAUDE_CODE, id="new", folder="~/.new")
    monkeypatch.setitem(AGENTS, "new", agent)

    assert "~/.new/settings.json" in take_snapshot(store, "other").sources["files"]
    assert take_snapshot(store, "test", before).sources["files"] == {}
    assert take_snapshot(store, "test", Snapshot(1)).sources["files"] == {}


def test_session_of_the_first_version_watches_the_same_files(
    home: Path, tmp_path: Path, store: Store
) -> None:
    names = {
        ".claude/settings.json",
        ".claude/CLAUDE.md",
        ".codex/hooks.json",
        ".cursor/mcp.json",
        "moved/config.toml",
    }
    for name in names:
        (home / name).parent.mkdir(exist_ok=True)
        (home / name).write_text("x")
    session = store.session("old")
    session.save("before", {"created_at": 1, "sources": {}, "codex_folder": f"{home}/moved"})

    after = take_snapshot(store, "old", session.snapshot("before"))

    assert after.sources["files"].keys() == {f"~/{name}" for name in names}


def test_codex_folder_behind_a_link_is_listed_once(
    home: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / ".codex").mkdir()
    (home / ".codex/AGENTS.md").write_text("x")
    (home / "link").symlink_to(home / ".codex")
    monkeypatch.setenv("CODEX_HOME", str(home / "link"))

    assert list(take_snapshot(store, "test").sources["files"]) == ["~/.codex/AGENTS.md"]


def test_our_own_programs_are_no_leftovers() -> None:
    # The same as a package manager that is asked for its list at this moment.
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; print(flush=True); time.sleep(60)"],
        env={**os.environ, "AFTERMATH_SESSION": "mine"},
        stdout=subprocess.PIPE,
    )
    try:
        assert child.stdout
        child.stdout.readline()
        found = {item["pid"] for item in processes.collect("mine").values()}
    finally:
        child.kill()
        child.communicate()

    assert child.pid not in found


def test_autostart_is_tracked(home: Path, store: Store) -> None:
    agent = home / "Library/LaunchAgents/com.example.plist"
    agent.parent.mkdir(parents=True)
    agent.write_text("<plist/>")
    assert list(take_snapshot(store, "test").sources["autostart"]) == [
        "~/Library/LaunchAgents/com.example.plist"
    ]

    (home / "fake/crontab").write_text("@daily echo API_KEY=hunter2")
    first = take_snapshot(store, "test").sources["autostart"]["crontab"]
    (home / "fake/crontab").write_text("@hourly echo API_KEY=hunter2")
    second = take_snapshot(store, "test").sources["autostart"]["crontab"]

    # Only a hash is kept, because cron jobs may contain secrets.
    assert first.keys() == {"sha256"}
    assert first != second


def test_unreadable_crontab_is_reported(home: Path, store: Store) -> None:
    (home / "fake/crontab-error").write_text("you are not allowed to use crontab")

    snapshot = take_snapshot(store, "test")

    assert "autostart" not in snapshot.sources
    assert snapshot.unavailable["autostart"] == (
        "crontab failed: you are not allowed to use crontab"
    )


def test_too_many_files_are_reported(
    home: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(files, "_MAX_FILES", 2)
    (home / ".config").mkdir()
    for name in "ab":
        (home / ".config" / name).write_text("x")
    assert len(files.collect(store)) == 2

    (home / ".config/c").write_text("x")

    (home / ".zshrc").write_text("x")
    snapshot = take_snapshot(store, "test")

    # The other places are still checked.
    assert snapshot.sources["files"].keys() == {"~/.config", "~/.zshrc"}
    assert unreadable_sources(snapshot, snapshot) == {"~/.config": "more than 2 files"}


def test_process_without_a_port_is_a_leftover() -> None:
    session_id = f"gone-{os.getpid()}"  # Tests of another copy may run at the same time.
    # The shell ends at once, so the process loses its connection to us, as after a real agent.
    script = f"{sys.executable} -c 'import time; time.sleep(60)' >/dev/null 2>&1 & echo $!"
    marked = {**os.environ, "AFTERMATH_SESSION": session_id}
    pid = int(subprocess.run(["sh", "-c", script], env=marked, capture_output=True).stdout)
    found: list[tuple[str, Item]] = []
    deadline = time.monotonic() + 10
    try:
        while not found and time.monotonic() < deadline:
            # Other tests may run servers at the same time.
            items = processes.collect(session_id).items()
            found = [(key, item) for key, item in items if item["from_agent"]]
        [(key, item)] = found
        assert key == f"{pid}@{int(psutil.Process(pid).create_time())}"
        assert item["pid"] == pid
        assert item["ports"] == []
    finally:
        os.kill(pid, signal.SIGKILL)


def test_helper_of_a_running_agent_is_no_leftover() -> None:
    # The agent is a Python program, because macOS hides the environment of its own shell.
    session_id = f"running-{os.getpid()}"
    agent = f"""
import subprocess, sys
helper = subprocess.Popen(
    [sys.executable, "-c", "import time; print(flush=True); time.sleep(60)"],
    stdout=subprocess.PIPE,
)
helper.stdout.readline()
check = '''
from aftermath.collectors import processes
print([item["pid"] for item in processes.collect("{session_id}").values() if item["from_agent"]])
'''
subprocess.run([sys.executable, "-c", check])
helper.kill()
"""
    result = subprocess.run(
        [sys.executable, "-c", agent],
        env={**os.environ, "AFTERMATH_SESSION": session_id},
        capture_output=True,
        text=True,
    )

    assert result.stdout == "[]\n", result.stderr


def test_npm_warning_does_not_hide_the_packages(home: Path, store: Store) -> None:
    (home / "fake/npm-warning").touch()
    (home / "fake/npm").write_text('{"error": {}, "dependencies": {"eslint": {"version": "9"}}}')

    assert take_snapshot(store, "test").sources["npm"] == {"eslint": {"version": "9"}}


def test_large_file_is_tracked_without_a_copy(home: Path, store: Store) -> None:
    (home / ".zshrc").write_bytes(b"x" * 1_000_001)

    item = files.collect(store)["~/.zshrc"]

    assert item["sha256"] == hashlib.sha256(b"x" * 1_000_001).hexdigest()
    assert not item["backup"]


def test_unreadable_file_is_not_a_missing_one(home: Path, store: Store) -> None:
    (home / ".zshrc").symlink_to(".zshrc")  # A link to itself.
    (home / ".bashrc").symlink_to("nowhere")

    items = files.collect(store)

    assert "unreadable" in items["~/.zshrc"]
    assert items["~/.bashrc"] == {"link": "nowhere"}


def test_processes_are_searched_in_the_outer_sessions_too(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    searched = []

    def collect(session_id: str, outer_ids: list[str]) -> dict[str, Item]:
        searched.append((session_id, outer_ids))
        return {}

    monkeypatch.setattr(processes, "collect", collect)
    store.session("inner").save("nested", ["outer", "inner"])

    take_snapshot(store, "inner")

    assert searched == [("inner", ["outer", "inner"])]


def test_go_program_is_tracked_also_in_a_moved_folder(
    home: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOPATH", str(home / "moved"))
    for folder in ("go/bin", "moved/bin"):
        (home / folder).mkdir(parents=True)
        (home / folder / "gopls").write_bytes(b"x")

    files = take_snapshot(store, "test").sources["files"]

    assert {"~/go/bin/gopls", "~/moved/bin/gopls"} <= files.keys()


@pytest.mark.parametrize(
    "name",
    [
        ".kube/config",
        ".docker/config.json",
        ".bundle/config",
        ".yarnrc.yml",
        ".gradle/gradle.properties",
        ".nuget/NuGet/NuGet.Config",
    ],
)
def test_settings_that_may_hold_a_login_are_tracked_without_a_copy(
    home: Path, store: Store, name: str
) -> None:
    (home / name).parent.mkdir(parents=True, exist_ok=True)
    (home / name).write_text("x")

    item = files.collect(store)[f"~/{name}"]

    assert item["secret"] and not item["backup"]


def test_code_of_composer_packages_is_not_listed_as_settings(home: Path, store: Store) -> None:
    (home / ".config/composer/vendor/demo").mkdir(parents=True)
    (home / ".config/composer/vendor/demo/a.php").write_text("x")

    assert take_snapshot(store, "test").sources["files"] == {}


def test_new_source_is_not_added_to_an_open_session(store: Store) -> None:
    before = take_snapshot(store, "test")
    before.known_sources = None  # As saved by version 0.0.1.

    after = take_snapshot(store, "test", before)

    assert "npm" in after.sources
    assert "gem" not in after.sources
    assert "pip" not in after.sources
