"""Track globally installed packages."""

import json
import os
import re
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from aftermath import shell
from aftermath.collectors.folders import matching
from aftermath.models import CollectorError, Item


def _parse_lines(output: str) -> dict[str, str]:
    """Read lines such as `ripgrep 14.1.0`."""
    rows = (line.split(maxsplit=1) for line in output.splitlines())
    return {row[0]: row[1] for row in rows if len(row) == 2}


def _parse_npm(output: str) -> dict[str, str]:
    data = json.loads(output)
    if "error" in data and "dependencies" not in data:
        # The folder for global packages appears with the first of them.
        missing = re.search(r"ENOENT.* lstat '(.+)'", data["error"].get("summary", ""))
        if missing and not Path(missing[1]).exists():
            return {}
        raise ValueError("npm reported an error instead of packages")
    dependencies = data.get("dependencies", {})
    return {name: details.get("version", "") for name, details in dependencies.items()}


def _npm_paths(output: str) -> dict[str, str]:
    dependencies = json.loads(output).get("dependencies", {})
    return {name: details["path"] for name, details in dependencies.items() if "path" in details}


def _parse_pnpm(output: str) -> dict[str, str]:
    data = json.loads(output)
    if not isinstance(data, list):
        raise ValueError("expected a list of pnpm global folders")
    packages = {}
    for folder in data:
        dependencies = folder.get("dependencies", {})
        for name, details in dependencies.items():
            packages[name] = details.get("version", "")
    return packages


def _parse_uv(output: str) -> dict[str, str]:
    # Lines that start with "-" name the commands of the tool above them.
    return _parse_lines("\n".join(x for x in output.splitlines() if not x.startswith("-")))


def _parse_cargo(output: str) -> dict[str, str]:
    packages = {}
    for line in output.splitlines():
        if not line or line[0].isspace():
            continue
        # Cargo may include a local path or Git URL after the version.
        match = re.fullmatch(r"([\w-]+) (v\d[\w.+-]*)(?: \(.*\))?:", line)
        if not match:
            raise ValueError("invalid cargo package header")
        packages[match[1]] = match[2]
    return packages


def _parse_gem(output: str) -> dict[str, str]:
    """Read lines such as `json (2.9.1, default: 2.7.2)`, without what comes with Ruby."""
    packages = {}
    for line in output.splitlines():
        match = re.fullmatch(r"([\w.-]+) \((.+)\)", line)
        if match:
            versions = [v for v in match[2].split(", ") if not v.startswith("default: ")]
            if versions:
                packages[match[1]] = ", ".join(versions)
    return packages


def _read_manifest(folders: tuple[str, ...], name: str, key: str) -> dict[str, str]:
    """Read the packages that the manager itself keeps in a JSON file, like in a project."""
    packages: dict[str, str] = {}
    for folder in folders:
        path = Path(folder).expanduser() / name
        with suppress(FileNotFoundError):
            packages |= json.loads(path.read_text()).get(key, {})
    return packages


def _read_yarn() -> dict[str, str]:
    return _read_manifest(("~/.config/yarn/global",), "package.json", "dependencies")


def _read_bun() -> dict[str, str]:
    folder = os.environ.get("BUN_INSTALL") or "~/.bun"
    return _read_manifest((f"{folder}/install/global",), "package.json", "dependencies")


def _read_composer() -> dict[str, str]:
    custom = os.environ.get("COMPOSER_HOME")
    folders = (custom,) if custom else ("~/.config/composer", "~/.composer")
    return _read_manifest(folders, "composer.json", "require")


def _read_dotnet() -> dict[str, str]:
    # The folders are named <tool>/<version>.
    return {path.parent.name: path.name for path in matching("~/.dotnet/tools/.store/*/*")}


@dataclass(frozen=True)
class PackageFiles:
    """A package manager that is quicker and safer to read without running it."""

    read: Callable[[], dict[str, str]]
    uninstall: str

    def collect(self) -> dict[str, Item]:
        try:
            versions = self.read()
        except (ValueError, AttributeError, TypeError) as error:
            raise CollectorError("cannot read the list of packages") from error
        return {name: {"version": version} for name, version in versions.items()}


@dataclass(frozen=True)
class PackageManager:
    list_command: tuple[str, ...]
    parse: Callable[[str], dict[str, str]]
    uninstall: str
    # npm exits with an error for harmless warnings, but still prints a valid list.
    fails_on_warnings: bool = False
    # Where each package is, for a manager that changes its folder with settings or Node.
    parse_paths: Callable[[str], dict[str, str]] | None = None

    def collect(self) -> dict[str, Item]:
        result = shell.run(*self.list_command)
        if result.returncode and not self.fails_on_warnings:
            raise CollectorError(f"{self.list_command[0]} failed: {shell.error_text(result)}")
        try:
            versions = self.parse(result.stdout)
            paths = self.parse_paths(result.stdout) if self.parse_paths else {}
        except (ValueError, AttributeError, TypeError) as error:
            raise CollectorError(f"cannot read {self.list_command[0]} output") from error
        items: dict[str, Item] = {name: {"version": version} for name, version in versions.items()}
        for name, path in paths.items():
            items[name]["path"] = path
        return items


MANAGERS: dict[str, PackageManager | PackageFiles] = {
    "brew": PackageManager(
        ("brew", "list", "--versions", "--formula"), _parse_lines, "brew uninstall"
    ),
    "brew cask": PackageManager(
        ("brew", "list", "--versions", "--cask"), _parse_lines, "brew uninstall --cask"
    ),
    "npm": PackageManager(
        ("npm", "ls", "-g", "--json", "--long", "--depth=0"),
        _parse_npm,
        "npm uninstall -g",
        fails_on_warnings=True,
        parse_paths=_npm_paths,
    ),
    "pnpm": PackageManager(("pnpm", "ls", "-g", "--json"), _parse_pnpm, "pnpm remove -g"),
    "uv": PackageManager(("uv", "tool", "list"), _parse_uv, "uv tool uninstall"),
    "pipx": PackageManager(("pipx", "list", "--short"), _parse_lines, "pipx uninstall"),
    "cargo": PackageManager(("cargo", "install", "--list"), _parse_cargo, "cargo uninstall"),
    "gem": PackageManager(("gem", "list", "--local"), _parse_gem, "gem uninstall"),
    "yarn": PackageFiles(_read_yarn, "yarn global remove"),
    "bun": PackageFiles(_read_bun, "bun remove -g"),
    "composer": PackageFiles(_read_composer, "composer global remove"),
    "dotnet": PackageFiles(_read_dotnet, "dotnet tool uninstall -g"),
}
