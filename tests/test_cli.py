import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aftermath.cli import app
from aftermath.collectors import _FIRST_SOURCES
from aftermath.models import Snapshot
from aftermath.storage import Store


def aftermath(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, args)
    assert result.exit_code == code, result.output
    return result.output


def latest() -> str:
    return Store().sessions()[0].id


def test_snap_then_diff(home: Path) -> None:
    (home / ".zshrc").write_text("old\n")
    aftermath("snap")
    (home / ".zshrc").write_text("old\nnew\n")
    (home / "fake/npm").write_text('{"dependencies": {"eslint": {"version": "9"}}}')

    output = aftermath("diff", "--patch")

    assert "~/.zshrc" in output
    assert "+new" in output
    assert "eslint 9" in output


def test_secret_content_is_never_printed(home: Path) -> None:
    aftermath("snap")
    (home / ".zshrc").write_text("export API_KEY=hunter2")

    assert "hunter2" not in aftermath("diff", "--patch")
    assert "hunter2" not in aftermath("diff", "--json")


def test_run_reports_changes_and_keeps_the_exit_code() -> None:
    output = aftermath("run", "--", "sh", "-c", "echo x > ~/.zshrc; exit 7", code=7)

    assert "~/.zshrc" in output


def test_run_finds_a_server_left_behind() -> None:
    # Start a server that outlives its parent, as an agent would.
    script = (
        "import subprocess, sys;"
        "subprocess.Popen([sys.executable, '-m', 'http.server', '0', '--bind', '127.0.0.1'],"
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)"
    )
    aftermath("run", "--", sys.executable, "-c", script)
    changes = json.loads(aftermath("diff", "--json"))["changes"]
    servers = [
        c["after"] for c in changes if c["source"] == "processes" and c["after"]["from_agent"]
    ]
    for server in servers:
        os.kill(server["pid"], signal.SIGKILL)

    assert len(servers) == 1
    assert "http.server" in servers[0]["command"]


def test_run_with_unknown_program_does_not_hide_the_latest_session() -> None:
    aftermath("snap")
    session = latest()

    aftermath("run", "--", "no-such-agent", code=127)

    assert latest() == session


def test_helpful_error_without_sessions() -> None:
    assert "no sessions yet" in aftermath("diff", code=2)


def test_check_is_clean_then_finds_a_leftover(home: Path) -> None:
    aftermath("snap")
    assert "Clean" in aftermath("check")

    (home / ".zshrc").write_text("x")

    assert "~/.zshrc" in aftermath("check", code=1)


def test_agent_can_check_itself_inside_run() -> None:
    check = f"{sys.executable} -m aftermath check"

    aftermath("run", "--", "sh", "-c", check, code=0)
    aftermath("run", "--", "sh", "-c", f"echo x > ~/.zshrc; {check}", code=1)


def test_undo_restores_and_moves_new_files_to_trash(home: Path) -> None:
    (home / ".zshrc").write_text("old")
    (home / ".zshrc").chmod(0o640)
    aftermath("run", "--", "sh", "-c", "echo new > ~/.zshrc; echo new > ~/.profile")

    aftermath("undo", latest(), "--yes")

    assert (home / ".zshrc").read_text() == "old"
    assert (home / ".zshrc").stat().st_mode & 0o777 == 0o640
    assert not (home / ".profile").exists()
    trashed = [path.name for path in home.rglob("trash/**/*") if path.is_file()]
    assert sorted(trashed) == [".profile", ".zshrc"]
    assert "~/.zshrc" not in aftermath("diff")


def test_undo_brings_back_a_deleted_file(home: Path) -> None:
    (home / ".zshrc").write_text("old")
    aftermath("run", "--", "sh", "-c", "rm ~/.zshrc")

    aftermath("undo", latest(), "--yes")

    assert (home / ".zshrc").read_text() == "old"


def test_undo_never_overwrites_later_edits(home: Path) -> None:
    (home / ".zshrc").write_text("old")
    aftermath("run", "--", "sh", "-c", "echo agent > ~/.zshrc")
    (home / ".zshrc").write_text("mine")

    assert "changed again" in aftermath("undo", latest(), "--yes")
    assert (home / ".zshrc").read_text() == "mine"


def test_undo_keeps_symlinks(home: Path) -> None:
    (home / "dotfiles").write_text("old")
    (home / ".zshrc").symlink_to(home / "dotfiles")
    aftermath("run", "--", "sh", "-c", "echo agent > ~/.zshrc")

    aftermath("undo", latest(), "--yes")

    assert (home / ".zshrc").is_symlink()
    assert (home / "dotfiles").read_text() == "old"


def test_undo_changes_nothing_without_consent(home: Path) -> None:
    aftermath("run", "--", "sh", "-c", "echo agent > ~/.zshrc")

    aftermath("undo", "--dry-run")
    aftermath("undo", code=1)  # No terminal to confirm in.

    assert (home / ".zshrc").exists()


def test_undo_suggests_commands_for_packages(home: Path) -> None:
    aftermath("run", "--", "sh", "-c", "echo 'fd 10' > ~/fake/brew--formula")

    assert "brew uninstall fd" in aftermath("undo", latest(), "--yes")


def test_check_does_not_claim_clean_when_a_source_is_broken(home: Path) -> None:
    aftermath("snap")
    (home / "fake/npm").write_text("broken")

    output = aftermath("check", code=2)

    assert "npm" in output
    assert "Clean" not in output
    assert "Nothing changed" not in aftermath("diff")


def test_undo_without_questions_needs_a_session() -> None:
    aftermath("snap")

    assert "needs a session id" in aftermath("undo", "--yes", code=2)


def test_undo_does_not_follow_a_link_that_changed(home: Path) -> None:
    for name in ("one", "two"):
        (home / name).mkdir()
        (home / name / "init.lua").write_text(name)
    (home / ".config").mkdir()
    (home / ".config/nvim").symlink_to(home / "one")
    aftermath("run", "--", "sh", "-c", "ln -sfn ~/two ~/.config/nvim")

    assert "folder link" in aftermath("undo", latest(), "--yes")

    assert (home / "two/init.lua").read_text() == "two"


def test_undo_without_questions_needs_an_ended_session(home: Path) -> None:
    aftermath("snap")
    (home / ".zshrc").write_text("mine")

    aftermath("undo", latest(), "--yes", code=2)

    assert (home / ".zshrc").read_text() == "mine"


def test_passwords_in_error_messages_are_hidden(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = home / "broken"
    broken.mkdir()
    (broken / "uv").write_text("#!/bin/sh\necho 'url https://me:hunter2@host' >&2; exit 1\n")
    (broken / "uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{broken}:{os.environ['PATH']}")
    aftermath("snap")

    assert "hunter2" not in aftermath("check", code=2)


def test_undo_reaches_a_codex_folder_outside_home(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path.resolve() / "codex"
    folder.mkdir()
    (folder / "config.toml").write_text("old")
    monkeypatch.setenv("CODEX_HOME", str(folder))
    aftermath(
        "run", "--", "sh", "-c", 'cd "$CODEX_HOME"; echo new > config.toml; echo x > AGENTS.md'
    )

    aftermath("undo", latest(), "--yes")

    assert (folder / "config.toml").read_text() == "old"
    assert not (folder / "AGENTS.md").exists()
    trashed = [path.name for path in home.rglob("trash/**/*") if path.is_file()]
    assert sorted(trashed) == ["AGENTS.md", "config.toml"]


def test_long_lines_stay_whole(home: Path) -> None:
    package, folder, line = "p" * 90, "f" * 90, "word " * 40
    script = f"echo '{package} 1' > ~/fake/brew--formula; echo '{line}' > ~/.zshrc"
    aftermath("run", "--", "sh", "-c", f"{script}; mkdir ~/.config; echo x > ~/.config/{folder}")

    output = aftermath("diff", "--patch")

    assert f"+{line}\n" in output
    # A name in the table may continue on the next line, but it is never cut.
    assert output.partition("---")[0].count("f") >= 90
    assert f"brew uninstall {package}\n" in aftermath("undo", latest(), "--dry-run")


def test_patch_without_the_stored_copy(home: Path) -> None:
    (home / ".zshrc").write_text("old")
    aftermath("snap")
    (home / ".zshrc").write_text("new")
    for backup in (Store().root / "backups").iterdir():
        backup.unlink()

    assert "~/.zshrc" in aftermath("diff", "--patch")


def test_undo_forgets_the_files_behind_a_new_link(home: Path) -> None:
    (home / "shared").mkdir()
    (home / "shared/init.lua").write_text("x")
    (home / ".config").mkdir()
    (home / ".config/untouched").write_text("x")
    aftermath("run", "--", "sh", "-c", "ln -s ~/shared ~/.config/nvim; echo x > ~/.config/nvimrc")

    output = aftermath("undo", latest(), "--yes")

    assert "init.lua: it is already gone" in output
    assert "Nothing changed" in aftermath("diff")
    assert (home / "shared/init.lua").exists()
    assert not (home / ".config/nvim").is_symlink()


def test_failed_undo_is_not_a_success(home: Path) -> None:
    folder = home / ".ssh"
    folder.mkdir()
    (folder / "config").write_text("old")
    aftermath("run", "--", "sh", "-c", "echo new > ~/.ssh/config; echo x > ~/.zshrc")
    folder.chmod(0o500)

    output = aftermath("undo", latest(), "--yes", code=1)

    folder.chmod(0o700)
    assert "Could not undo ~/.ssh/config" in output
    assert not (home / ".zshrc").exists()


def test_undo_works_when_the_saved_end_could_not_read_files(home: Path) -> None:
    aftermath("snap")
    session = Store().sessions()[0]
    session.save_snapshot("after", Snapshot(0, {}, {"files": "too many"}))
    session.save("progress", {"actions": 0})
    session.log_action("Bash", "echo x > ~/.zshrc")
    (home / ".zshrc").write_text("x")

    result = CliRunner().invoke(app, ["undo", session.id], input="y\n")

    assert "Undone: ~/.zshrc" in result.output


def test_file_names_that_are_not_text_can_be_printed() -> None:
    aftermath("snap")
    item = {"link": "x"}
    Store().sessions()[0].save_snapshot("after", Snapshot(0, {"files": {"~/a\udcff": item}}))

    result = subprocess.run(
        [sys.executable, "-m", "aftermath", "diff"],
        env={**os.environ, "PYTHONIOENCODING": "utf-8:strict"},
        capture_output=True,
        text=True,
    )

    assert "~/a\\udcff" in result.stdout, result.stderr


def test_damaged_session_does_not_hide_the_others() -> None:
    aftermath("snap")
    good = latest()
    aftermath("snap")
    damaged = Store().sessions()[0]
    (damaged.folder / "before.json").write_text("{")

    output = aftermath("list")

    assert good in output
    assert f"session {damaged.id} is damaged" in output
    assert "is damaged" in " ".join(aftermath("diff", damaged.id, code=2).split())


def test_patch_shows_what_cannot_be_seen(home: Path) -> None:
    (home / ".zshrc").write_text("a\n")
    aftermath("snap")
    (home / ".zshrc").write_bytes(b"a\r\n")
    (home / ".bashrc").write_text("\x1b[2Jhidden")

    output = aftermath("diff", "--patch")

    assert "~/.zshrc: only the ends of lines changed" in output
    assert r"+\x1b[2Jhidden" in output


def test_undo_brings_back_the_missing_target_of_a_link(home: Path) -> None:
    (home / "dot").mkdir()
    (home / "dot/zshrc").write_text("old")
    (home / ".zshrc").symlink_to(home / "dot/zshrc")
    aftermath("run", "--", "sh", "-c", "rm -r ~/dot")

    aftermath("undo", latest(), "--yes")

    assert (home / ".zshrc").is_symlink()
    assert (home / "dot/zshrc").read_text() == "old"


def test_undo_through_one_name_is_enough_for_a_file_with_two(home: Path) -> None:
    (home / ".config").mkdir()
    (home / ".config/a").write_text("old")
    (home / ".config/b").symlink_to("a")
    aftermath("run", "--", "sh", "-c", "echo new > ~/.config/a")

    assert "Already restored: ~/.config/b" in aftermath("undo", latest(), "--yes")
    assert "~/.config" not in aftermath("diff")


def test_undo_does_not_replace_a_folder(home: Path) -> None:
    (home / ".zshrc").write_text("old")
    aftermath("run", "--", "sh", "-c", "rm ~/.zshrc; mkdir ~/.zshrc")

    assert "a folder is in its place" in aftermath("undo", latest(), "--yes")


def test_undo_does_not_restore_a_damaged_copy(home: Path) -> None:
    (home / ".zshrc").write_text("old")
    aftermath("run", "--", "sh", "-c", "echo new > ~/.zshrc")
    for backup in (Store().root / "backups").iterdir():
        backup.write_bytes(b"")

    assert "the stored copy is damaged" in aftermath("undo", latest(), "--yes", code=1)
    assert (home / ".zshrc").read_text() == "new\n"


@pytest.mark.parametrize("name", ["nested", "progress"])
def test_damaged_part_of_a_session_stops_only_that_session(name: str) -> None:
    aftermath("snap")
    damaged = latest()
    (Store().session(damaged).folder / f"{name}.json").write_text("{")
    aftermath("snap")

    assert "Clean" in aftermath("check")
    assert "is damaged" in " ".join(aftermath("check", damaged, code=2).split())


def test_session_of_a_newer_version_is_reported_not_a_crash() -> None:
    aftermath("snap")
    session = Store().sessions()[0]
    session.save("before", {**session.load("before"), "invented_later": 1})

    assert "is damaged" in " ".join(aftermath("check", session.id, code=2).split())


def test_another_opinion_on_secrets_is_no_change(home: Path) -> None:
    (home / ".zshrc").write_text("old")
    aftermath("snap")
    session = Store().sessions()[0]
    before = session.load("before")
    before["sources"]["files"]["~/.zshrc"] |= {"secret": True, "backup": False}
    before["sources"]["files"]["~/.config/x/vendor/a.lua"] = {"sha256": "x"}
    # As saved by version 0.0.1.
    before["known_sources"] = before["watched"] = None
    before["sources"] = {k: v for k, v in before["sources"].items() if k in _FIRST_SOURCES}
    session.save("before", before)
    (home / "bin").mkdir()
    (home / "bin/tool").write_text("not watched then")

    assert "Clean" in aftermath("check")
