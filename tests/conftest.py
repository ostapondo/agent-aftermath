"""Every test gets an empty home folder and fake package managers.

Nothing here may read or change the real settings of whoever runs the tests.
"""

import os
import subprocess
from pathlib import Path

import pytest

from aftermath.actions import Action
from aftermath.storage import Store

# A test that undoes its patches must not get back to the real home folder.
os.environ["HOME"] = os.environ["USERPROFILE"] = "/no-real-home-in-tests"

FAKE_TOOLS = {
    "brew": """
test "$1 $2" = "list --versions" || exit 1
cat "$HOME/fake/brew$3" 2>/dev/null; exit 0""",
    "npm": """
test "$*" = "ls -g --json --long --depth=0" || exit 1
cat "$HOME/fake/npm" 2>/dev/null || echo "{}"
[ ! -f "$HOME/fake/npm-warning" ]
""",
    "pnpm": 'test "$*" = "ls -g --json" || exit 1; cat "$HOME/fake/pnpm" 2>/dev/null || echo "[]"',
    "uv": 'test "$*" = "tool list" || exit 1; cat "$HOME/fake/uv" 2>/dev/null; exit 0',
    "pipx": 'test "$*" = "list --short" || exit 1; cat "$HOME/fake/pipx" 2>/dev/null; exit 0',
    "cargo": 'test "$*" = "install --list" || exit 1; cat "$HOME/fake/cargo" 2>/dev/null; exit 0',
    "gem": 'test "$*" = "list --local" || exit 1; cat "$HOME/fake/gem" 2>/dev/null; exit 0',
    "docker": """
[ -f "$HOME/fake/docker-error" ] && { cat "$HOME/fake/docker-error" >&2; exit 1; }
case "$*" in
    'ps --all --format [{{json .Names}},{{json .ID}},'*',{{json .Ports}}]') ;;
    'volume ls --format [{{json .Name}},{{json .Driver}}]') ;;
    *) echo "unknown command: $*" >&2; exit 1 ;;
esac
cat "$HOME/fake/docker-$1" 2>/dev/null; exit 0""",
    "crontab": """
[ "$*" = "-l" ] || exit 1
[ -f "$HOME/fake/crontab-error" ] && { cat "$HOME/fake/crontab-error" >&2; exit 1; }
cat "$HOME/fake/crontab" 2>/dev/null || { echo "no crontab for you" >&2; exit 1; }""",
}


@pytest.fixture(scope="session")
def tools(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # Shared by all tests, because macOS scans every new program and that is slow.
    folder = tmp_path_factory.mktemp("tools")
    for name, script in FAKE_TOOLS.items():
        (folder / name).write_text(f"#!/bin/sh\n{script}\n")
        (folder / name).chmod(0o755)
        # The first start waits for that scan, which may take longer than our own time limit.
        subprocess.run([folder / name], capture_output=True)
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
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("BUN_INSTALL", raising=False)
    monkeypatch.delenv("COMPOSER_HOME", raising=False)
    monkeypatch.delenv("GOPATH", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("QWEN_HOME", raising=False)
    monkeypatch.delenv("GEMINI_CLI_HOME", raising=False)
    monkeypatch.delenv("OPENCODE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("KIMI_CODE_HOME", raising=False)
    monkeypatch.delenv("KIRO_HOME", raising=False)
    monkeypatch.delenv("COPILOT_HOME", raising=False)
    monkeypatch.delenv("GROK_HOME", raising=False)
    monkeypatch.delenv("GROK_HOOK_EVENT", raising=False)
    return home


@pytest.fixture
def store() -> Store:
    return Store()


def assert_mentions(actions: list[Action], names: list[str]) -> None:
    assert len(actions) == len(names)
    assert all(action.mentions(name) for action, name in zip(actions, names, strict=True))
