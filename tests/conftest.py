"""Every test gets an empty home folder and fake package managers.

Nothing here may read or change the real settings of whoever runs the tests.
"""

from pathlib import Path

import pytest

from aftermath.storage import Store

FAKE_TOOLS = {
    "brew": 'for arg; do last=$arg; done; cat "$HOME/fake/brew$last" 2>/dev/null; exit 0',
    "npm": 'cat "$HOME/fake/npm" 2>/dev/null || echo "{}"',
    "pnpm": 'test "$*" = "ls -g --json" || exit 1; cat "$HOME/fake/pnpm" 2>/dev/null || echo "[]"',
    "uv": 'cat "$HOME/fake/uv" 2>/dev/null; exit 0',
    "pipx": 'cat "$HOME/fake/pipx" 2>/dev/null; exit 0',
    "cargo": 'test "$*" = "install --list" || exit 1; cat "$HOME/fake/cargo" 2>/dev/null; exit 0',
    "docker": """
[ -f "$HOME/fake/docker-error" ] && { cat "$HOME/fake/docker-error" >&2; exit 1; }
cat "$HOME/fake/docker-$1" 2>/dev/null; exit 0""",
    "crontab": 'cat "$HOME/fake/crontab" 2>/dev/null || { echo "no crontab for you" >&2; exit 1; }',
}


@pytest.fixture(scope="session")
def tools(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # Shared by all tests, because macOS scans every new program and that is slow.
    folder = tmp_path_factory.mktemp("tools")
    for name, script in FAKE_TOOLS.items():
        (folder / name).write_text(f"#!/bin/sh\n{script}\n")
        (folder / name).chmod(0o755)
    return folder


@pytest.fixture(autouse=True)
def home(tmp_path: Path, tools: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    (home / "fake").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # The home folder on Windows.
    monkeypatch.chdir(home)  # Otherwise the worktrees of this repository would be listed.
    monkeypatch.setattr("aftermath.shell._USUAL_FOLDERS", ())
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.delenv("AFTERMATH_STORE", raising=False)
    monkeypatch.delenv("AFTERMATH_SESSION", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return home


@pytest.fixture
def store() -> Store:
    return Store()
