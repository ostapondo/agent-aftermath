from pathlib import Path

import pytest

from aftermath import shell
from aftermath.models import CollectorError

# Prints which version was used, or fails like Corepack if that version is not downloaded.
FAKE_COREPACK = """#!/bin/sh
[ "$COREPACK_ENABLE_NETWORK" = 0 ] || { echo "used the network"; exit 0; }
[ "$COREPACK_ENABLE_PROJECT_SPEC" = 0 ] && version=usual || version=project
[ -f "$HOME/$version" ] || { echo "Network access disabled" >&2; exit 1; }
echo $version
"""


@pytest.mark.parametrize(
    ("downloaded", "used"),
    [(["usual", "project"], "usual"), (["usual"], "usual"), (["project"], "project"), ([], "")],
)
def test_corepack_uses_only_downloaded_versions(
    home: Path, monkeypatch: pytest.MonkeyPatch, downloaded: list[str], used: str
) -> None:
    program = home / "corepack/dist/pnpm.js"
    program.parent.mkdir(parents=True)
    program.write_text(FAKE_COREPACK)
    program.chmod(0o755)
    (home / "bin").mkdir()
    (home / "bin/pnpm").symlink_to(program)
    monkeypatch.setenv("PATH", f"{home}/bin:/usr/bin:/bin")
    for version in downloaded:
        (home / version).touch()

    result = shell.run("pnpm", "ls")

    assert result.stdout.strip() == used
    assert (result.returncode == 0) == bool(used)


def test_programs_are_kept_quiet_and_find_their_own_tools(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shell, "_USUAL_FOLDERS", (str(home / "usual"),))
    names = ("HOMEBREW_NO_AUTO_UPDATE", "NO_UPDATE_NOTIFIER", "COREPACK_ENABLE_NETWORK", "LC_ALL")
    script = "\n".join(f'echo "${name}"' for name in (*names, "PATH"))

    values = shell.run("sh", "-c", script).stdout.splitlines()

    assert values[:4] == ["1", "1", "0", "C"]
    assert values[4].endswith(f":{home}/usual")


def test_error_names_the_program(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (home / "broken").write_text("\0not a program")
    (home / "broken").chmod(0o755)
    monkeypatch.setenv("PATH", str(home))

    with pytest.raises(CollectorError, match=r"^broken failed: "):
        shell.run("broken")


def test_program_that_hangs_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "_TIMEOUT_SECONDS", 0.1)

    with pytest.raises(CollectorError, match="timed out"):
        shell.run("sleep", "20")
