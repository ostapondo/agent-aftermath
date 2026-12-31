"""Track settings files that agents tend to edit."""

import hashlib
import os
import stat
from collections.abc import Iterator
from pathlib import Path

from aftermath.models import CollectorError, Item
from aftermath.secrets import is_secret_file
from aftermath.storage import Store

WATCHED = (
    "~/.zshrc",
    "~/.zprofile",
    "~/.zshenv",
    "~/.zlogin",
    "~/.bashrc",
    "~/.bash_profile",
    "~/.profile",
    "~/.gitconfig",
    "~/.npmrc",
    "~/.pypirc",
    "~/.ssh/config",
    "~/.ssh/authorized_keys",
    "~/.claude/settings.json",
    "~/.claude/CLAUDE.md",
    "~/.cursor/mcp.json",
    "~/.config",
    "~/.local/bin",
)
_CODEX_FILES = ("config.toml", "hooks.json", "AGENTS.md")
_IGNORED_FOLDERS = {".git", "node_modules", "__pycache__", "cache", "Cache", "logs"}
_MAX_BACKUP_BYTES = 1_000_000
_MAX_FILES = 20_000


def codex_folder() -> Path:
    default = Path.home() / ".codex"
    # Without links in the path, undo can tell that it still leads to the same place.
    custom = Path(os.environ.get("CODEX_HOME") or default).resolve()
    return default if custom == default.resolve() else custom


def watched(codex_folder: str | None) -> tuple[str, ...]:
    default = str(Path.home() / ".codex")
    folders = dict.fromkeys([default, codex_folder or default])
    return (*WATCHED, *(f"{folder}/{name}" for folder in folders for name in _CODEX_FILES))


def collect(store: Store, watched: tuple[str, ...] = WATCHED) -> dict[str, Item]:
    items: dict[str, Item] = {}
    for name in watched:
        for path in _files_in(Path(name).expanduser(), items):
            item = describe(path, store)
            if item is not None:
                items[_short_name(path)] = item
            if len(items) > _MAX_FILES:
                # A link may lead to a huge folder, and hooks must stay fast.
                raise CollectorError(f"more than {_MAX_FILES} files in {name}")
    return items


def describe(path: Path, store: Store | None = None) -> Item | None:
    """Describe one file, and back it up if a store is given and the content is safe to keep."""
    link = None
    try:
        link = str(path.readlink()) if path.is_symlink() else None
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return {"link": link} if link else None
        content = path.read_bytes() if info.st_size <= _MAX_BACKUP_BYTES else None
        digest = _hash_large_file(path) if content is None else hashlib.sha256(content).hexdigest()
    except FileNotFoundError:
        # A link whose target is missing still exists; a missing file does not.
        return {"link": link} if link else None
    except OSError as error:
        return {"link": link, "unreadable": error.strerror}

    secret = content is not None and is_secret_file(path, content)
    safe_content = None if secret else content
    if store and safe_content is not None:
        store.add_backup(safe_content)
    return {
        "link": link,
        "sha256": digest,
        "mode": stat.S_IMODE(info.st_mode),
        "secret": secret,
        "backup": safe_content is not None,
    }


def _hash_large_file(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _files_in(root: Path, items: dict[str, Item]) -> Iterator[Path]:
    """Yield the files of a folder, also behind links, and add unreadable folders to the items."""
    if not _is_folder(root):
        yield root
        return

    def mark_unreadable(error: OSError) -> None:
        items[_short_name(Path(error.filename))] = {"link": None, "unreadable": error.strerror}

    # Links wait for their turn, so that a file is always listed under its real folder first.
    # Each one remembers only the folders on the way to it. Otherwise a new link to the same folder
    # could take over the files of an older one, which would then look removed.
    waiting: list[tuple[Path, set[Path]]] = [(root, set())]
    for start, visited_before in waiting:
        visited = set(visited_before)
        for folder, subfolders, files in os.walk(start, onerror=mark_unreadable):
            real_folder = Path(folder).resolve()
            if real_folder in visited:
                subfolders.clear()  # Links can form a loop.
                continue
            visited.add(real_folder)
            subfolders[:] = [name for name in subfolders if name not in _IGNORED_FOLDERS]
            links = [Path(folder, name) for name in subfolders if Path(folder, name).is_symlink()]
            waiting += [(link, visited) for link in links]
            yield from (*(Path(folder, name) for name in files), *links)


def _is_folder(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False  # describe() will report it as unreadable.


def _short_name(path: Path) -> str:
    if not path.is_relative_to(Path.home()):
        return str(path)
    return f"~/{path.relative_to(Path.home())}"
