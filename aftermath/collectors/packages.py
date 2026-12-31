"""Track globally installed packages."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from aftermath import shell
from aftermath.models import CollectorError, Item


def _parse_lines(output: str) -> dict[str, str]:
    """Read lines such as `ripgrep 14.1.0`."""
    rows = (line.split(maxsplit=1) for line in output.splitlines())
    return {row[0]: row[1] for row in rows if len(row) == 2}


def _parse_npm(output: str) -> dict[str, str]:
    data = json.loads(output)
    if "error" in data and "dependencies" not in data:
        raise ValueError("npm reported an error instead of packages")
    dependencies = data.get("dependencies", {})
    return {name: details.get("version", "") for name, details in dependencies.items()}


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


@dataclass(frozen=True)
class PackageManager:
    list_command: tuple[str, ...]
    parse: Callable[[str], dict[str, str]]
    uninstall: str
    # npm exits with an error for harmless warnings, but still prints a valid list.
    fails_on_warnings: bool = False

    def collect(self) -> dict[str, Item]:
        result = shell.run(*self.list_command)
        if result.returncode and not self.fails_on_warnings:
            raise CollectorError(f"{self.list_command[0]} failed: {shell.error_text(result)}")
        try:
            versions = self.parse(result.stdout)
        except (ValueError, AttributeError, TypeError) as error:
            raise CollectorError(f"cannot read {self.list_command[0]} output") from error
        return {name: {"version": version} for name, version in versions.items()}


MANAGERS = {
    "brew": PackageManager(
        ("brew", "list", "--versions", "--formula"), _parse_lines, "brew uninstall"
    ),
    "brew cask": PackageManager(
        ("brew", "list", "--versions", "--cask"), _parse_lines, "brew uninstall --cask"
    ),
    "npm": PackageManager(
        ("npm", "ls", "-g", "--json", "--depth=0"),
        _parse_npm,
        "npm uninstall -g",
        fails_on_warnings=True,
    ),
    "pnpm": PackageManager(("pnpm", "ls", "-g", "--json"), _parse_pnpm, "pnpm remove -g"),
    "uv": PackageManager(("uv", "tool", "list"), _parse_uv, "uv tool uninstall"),
    "pipx": PackageManager(("pipx", "list", "--short"), _parse_lines, "pipx uninstall"),
    "cargo": PackageManager(("cargo", "install", "--list"), _parse_cargo, "cargo uninstall"),
}
