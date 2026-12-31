"""Track Python packages installed with pip outside virtual environments.

The folders are read directly, because `pip list` knows only one of the installed Pythons, and in
an active virtual environment only that environment.
"""

import re
import shlex
import shutil
import sys
from pathlib import Path

from aftermath.collectors.folders import matching, short_name
from aftermath.models import Item

_FOLDERS = (
    # pip install --user
    "~/.local/lib/python3*/site-packages",
    "~/Library/Python/*/lib/python/site-packages",
    # The whole computer
    "/opt/homebrew/lib/python3*/site-packages",
    "/usr/local/lib/python3*/site-packages",
    "/usr/local/lib/python3*/dist-packages",
    "/Library/Frameworks/Python.framework/Versions/*/lib/python3*/site-packages",
    # Version managers
    "~/.pyenv/versions/*/lib/python3*/site-packages",
    "~/.local/share/uv/python/*/lib/python3*/site-packages",
    "~/.asdf/installs/python/*/lib/python3*/site-packages",
    "~/.local/share/mise/installs/python/*/lib/python3*/site-packages",
    "~/miniconda3/lib/python3*/site-packages",
    "~/anaconda3/lib/python3*/site-packages",
    "~/miniforge3/lib/python3*/site-packages",
)
# pip cannot remove these cleanly, and Homebrew packages are listed by Homebrew.
_OTHER_INSTALLERS = {"brew", "conda"}
_COME_WITH_PYTHON = {"pip", "setuptools", "wheel"}


def collect() -> dict[str, Item]:
    # Links such as cpython-3.12 and cpython-3.12.1 lead to the same folder.
    folders = {folder.resolve() for pattern in _FOLDERS for folder in matching(pattern)}
    items: dict[str, Item] = {}
    for folder in folders:
        items |= _packages_in(folder)
    return items


def _packages_in(folder: Path) -> dict[str, Item]:
    items: dict[str, Item] = {}
    python = _python_of(folder)
    for info in folder.iterdir():
        if info.suffix not in (".dist-info", ".egg-info") or _installer(info) in _OTHER_INSTALLERS:
            continue
        # demo_tool-1.0.dist-info, or demo_tool-1.0-py3.12.egg-info
        name, _, version = info.stem.partition("-")
        name = name.replace("_", "-")
        if name in _COME_WITH_PYTHON:
            continue
        # The same package may be installed for several Pythons.
        items[f"{name} (in {short_name(folder)})"] = {
            "version": re.sub(r"-py3[.\d]*$", "", version),
            "python": python,
        }
    return items


def _installer(info: Path) -> str:
    try:
        return (info / "INSTALLER").read_text().strip()
    except (FileNotFoundError, NotADirectoryError):
        return ""


def _python_of(folder: Path) -> str:
    """Return the Python that uses this folder: a full path, or a name if it is elsewhere."""
    # The user folder of macOS is ~/Library/Python/3.12/lib/python/site-packages.
    version = re.sub("^python", "", folder.parent.name) or folder.parents[2].name
    program = folder.parents[2] / f"bin/python{version}"
    if program.exists():
        return str(program)
    if version == "3.9" and sys.platform == "darwin" and not shutil.which(program.name):
        return "/usr/bin/python3"  # The one of Apple has no name with a version.
    return program.name


def uninstall_command(name: str, item: Item) -> str:
    # Homebrew and Linux distributions refuse to remove packages too without the variable.
    python, package = shlex.quote(item["python"]), shlex.quote(name.partition(" ")[0])
    return f"PIP_BREAK_SYSTEM_PACKAGES=1 {python} -m pip uninstall {package}"
