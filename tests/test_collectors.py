import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from aftermath.collectors import files, processes, take_snapshot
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

    assert "~/.config/nvim" in items
    assert "sha256" in items["~/.config/nvim/init.lua"]


def test_stored_data_is_private(home: Path, store: Store) -> None:
    (home / ".zshrc").write_text("x")
    files.collect(store)

    for path in store.root.rglob("*"):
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
    (home / "fake/uv").write_text("ruff v0.9.0\n- ruff\n")
    (home / "fake/cargo").write_text(
        "demo-tools v1.2.0-rc.1 (/tmp/demo tools):\n    demo\n    second\n"
        "ripgrep v14.1.0:\n    rg\n"
    )

    sources = take_snapshot(store, "test").sources

    assert sources["brew"] == {"ripgrep": {"version": "14.1.0"}}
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


def test_npm_error_is_not_an_empty_list(home: Path, store: Store) -> None:
    (home / "fake/npm").write_text('{"error": {"code": "EACCES"}}')

    assert "npm" in take_snapshot(store, "test").unavailable


def wait_for_port(process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if psutil.Process(process.pid).net_connections("tcp"):
            return
        time.sleep(0.05)
    raise TimeoutError("the test server did not start")


def test_process_belongs_only_to_the_session_that_started_it() -> None:
    server = subprocess.Popen(
        [sys.executable, "-m", "http.server", "0", "--bind", "127.0.0.1"],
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


def test_codex_folder_behind_a_link_is_listed_once(
    home: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / ".codex").mkdir()
    (home / ".codex/AGENTS.md").write_text("x")
    (home / "link").symlink_to(home / ".codex")
    monkeypatch.setenv("CODEX_HOME", str(home / "link"))

    assert list(take_snapshot(store, "test").sources["files"]) == ["~/.codex/AGENTS.md"]
