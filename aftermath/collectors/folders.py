"""Find folders by a pattern, and name them for people."""

from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path


def matching(pattern: str) -> Iterator[Path]:
    """Yield what a pattern such as `~/.nvm/versions/node/*` finds, except hidden names.

    Unlike glob(), it raises an error for a folder that cannot be read instead of skipping it.
    """
    first, *parts = Path(pattern).expanduser().parts
    found = [Path(first)]
    for part in parts:
        if "*" in part:
            found = [child for folder in found for child in _children(folder, part)]
        else:
            found = [folder / part for folder in found]
    yield from (path for path in found if _exists(path))


def _exists(path: Path) -> bool:
    # Path.exists() of new Pythons also says no if it is not allowed to look.
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def _children(folder: Path, pattern: str) -> list[Path]:
    try:
        children = sorted(folder.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []
    return [x for x in children if fnmatch(x.name, pattern) and not x.name.startswith(".")]


def short_name(path: Path) -> str:
    if not path.is_relative_to(Path.home()):
        return str(path)
    return f"~/{path.relative_to(Path.home())}"
