"""Packages that are read from files, without running the package manager."""

import json
from pathlib import Path

import pytest

from aftermath.actions import describe
from aftermath.collectors import python_packages, take_snapshot
from aftermath.compare import compare
from aftermath.storage import Store
from aftermath.undo import command_for


def install_python_package(folder: Path, name: str, installer: str = "pip") -> None:
    (folder / name).mkdir(parents=True)
    (folder / name / "INSTALLER").write_text(f"{installer}\n")


def test_gems_are_listed_without_those_of_ruby(home: Path, store: Store) -> None:
    (home / "fake/gem").write_text(
        "\n*** LOCAL GEMS ***\n\n"
        "bundler (default: 2.5.0)\njson (2.9.1, default: 2.7.2)\nnokogiri (1.16.0 arm64-darwin)\n"
    )

    assert take_snapshot(store, "test").sources["gem"] == {
        "json": {"version": "2.9.1"},
        "nokogiri": {"version": "1.16.0 arm64-darwin"},
    }


@pytest.mark.parametrize(
    ("source", "manifest", "key", "command"),
    [
        ("yarn", ".config/yarn/global/package.json", "dependencies", "yarn global remove"),
        ("bun", ".bun/install/global/package.json", "dependencies", "bun remove -g"),
        ("composer", ".composer/composer.json", "require", "composer global remove"),
    ],
)
def test_packages_in_a_manifest(
    home: Path, store: Store, source: str, manifest: str, key: str, command: str
) -> None:
    before = take_snapshot(store, "test")
    (home / manifest).parent.mkdir(parents=True)
    (home / manifest).write_text(json.dumps({key: {"demo/tool": "^1.2"}}))
    after = take_snapshot(store, "test", before)

    [change] = [change for change in compare(before, after) if change.source == source]

    assert change.after == {"version": "^1.2"}
    assert command_for(change) == f"{command} demo/tool"

    (home / manifest).write_text("not json")
    assert source in take_snapshot(store, "test").unavailable


def test_dotnet_tools_are_listed(home: Path, store: Store) -> None:
    (home / ".dotnet/tools/.store/dotnet-ef/9.0.1").mkdir(parents=True)

    assert take_snapshot(store, "test").sources["dotnet"] == {"dotnet-ef": {"version": "9.0.1"}}


def test_pip_packages_of_every_python_are_listed(home: Path, store: Store) -> None:
    before = take_snapshot(store, "test")
    linux = home / ".local/lib/python3.12/site-packages"
    mac = home / "Library/Python/3.15/lib/python/site-packages"
    pyenv = home / ".pyenv/versions/3.13.1/lib/python3.13/site-packages"
    install_python_package(linux, "demo_tool-1.0.dist-info")
    install_python_package(mac, "demo_tool-2.0.dist-info")
    install_python_package(pyenv, "old-3.0-py3.13.egg-info")
    install_python_package(pyenv, "numpy-2.0.dist-info", installer="brew")
    install_python_package(pyenv, "pip-26.0.dist-info")
    (home / ".pyenv/versions/3.13.1/bin").mkdir()
    (home / ".pyenv/versions/3.13.1/bin/python3.13").touch()
    (home / ".pyenv/versions/3.13").symlink_to("3.13.1")
    after = take_snapshot(store, "test", before)

    action = describe("Bash", "pip3 install demo_tool", 5)
    changes = [c for c in compare(before, after, [action]) if c.source == "pip"]

    assert {change.name: (change.after or {})["version"] for change in changes} == {
        "demo-tool (in ~/.local/lib/python3.12/site-packages)": "1.0",
        "demo-tool (in ~/Library/Python/3.15/lib/python/site-packages)": "2.0",
        "old (in ~/.pyenv/versions/3.13.1/lib/python3.13/site-packages)": "3.0",
    }
    assert [change.mentioned_at for change in changes] == [5, 5, 0]
    pip = "PIP_BREAK_SYSTEM_PACKAGES=1"
    assert [command_for(change) for change in changes] == [
        f"{pip} python3.12 -m pip uninstall demo-tool",
        f"{pip} python3.15 -m pip uninstall demo-tool",
        f"{pip} {(home / '.pyenv').resolve()}/versions/3.13.1/bin/python3.13 -m pip uninstall old",
    ]


def test_unreadable_python_folder_is_reported(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: str) -> None:
        raise PermissionError("not allowed")

    monkeypatch.setattr(python_packages, "matching", fail)

    assert "pip" in take_snapshot(store, "test").unavailable


def test_downloaded_versions_browsers_and_models_are_listed(home: Path, store: Store) -> None:
    names = (
        ".nvm/versions/node/v22.1.0",
        ".rustup/toolchains/nightly-aarch64-apple-darwin",
        ".cache/ms-playwright/chromium-1248",
        ".cache/huggingface/hub/models--demo--tiny",
    )
    for name in (*names, ".cache/ms-playwright/.links"):
        (home / name).mkdir(parents=True)
    (home / ".nvm/versions/node/current").symlink_to("v22.1.0")

    found = take_snapshot(store, "test").sources["downloads"]

    assert found == {f"~/{name}": {} for name in names}
