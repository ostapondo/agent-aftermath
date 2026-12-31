"""Track settings files that agents tend to edit."""

import hashlib
import os
import stat
from collections.abc import Iterable, Iterator
from pathlib import Path

from aftermath.agents import AGENTS
from aftermath.collectors.folders import short_name
from aftermath.models import Item, Snapshot
from aftermath.secrets import is_secret_file
from aftermath.storage import Store

WATCHED = (
    "~/.zshrc",
    "~/.zprofile",
    "~/.zshenv",
    "~/.zlogin",
    "~/.bashrc",
    "~/.bash_profile",
    "~/.bash_login",
    "~/.profile",
    "~/.gitconfig",
    "~/.npmrc",
    "~/.pypirc",
    "~/.ssh",
    "~/.config",
    "~/.local/bin",
    "~/bin",
    # Programs installed by `go install`, `deno install` and `dart pub global activate`
    "~/go/bin",
    "~/.deno/bin",
    "~/.pub-cache/bin",
    # Settings of languages and their package managers
    "~/.bunfig.toml",
    "~/.yarnrc",
    "~/.yarnrc.yml",
    "~/.pip/pip.conf",
    "~/Library/Application Support/pip/pip.conf",
    "~/.condarc",
    "~/.cargo/config.toml",
    "~/Library/Application Support/go/env",
    "~/.gemrc",
    "~/.bundle/config",
    "~/.m2/settings.xml",
    "~/.gradle/gradle.properties",
    "~/.gradle/init.d",
    "~/.nuget/NuGet/NuGet.Config",
    # Logins and clusters
    "~/.netrc",
    "~/.git-credentials",
    "~/.aws/config",
    "~/.aws/credentials",
    "~/.docker/config.json",
    "~/.kube/config",
)
# What version 0.0.1 watched.
_FIRST_WATCHED = (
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
    "~/.config",
    "~/.local/bin",
)
_FIRST_AGENT_FILES = ("~/.claude/settings.json", "~/.claude/CLAUDE.md", "~/.cursor/mcp.json")
_FIRST_CODEX_FILES = ("config.toml", "hooks.json", "AGENTS.md")
_IGNORED_FOLDERS = {".git", "node_modules", "vendor", "__pycache__", "cache", "Cache", "logs"}
# Every `git clone` from a new host changes these.
_IGNORED_FILES = {"known_hosts", "known_hosts.old"}
_MAX_BACKUP_BYTES = 1_000_000
_MAX_FILES = 20_000


def watched() -> list[str]:
    of_agents = [
        f"{folder}/{name}"
        for agent in AGENTS.values()
        # The default folder may still be in use, for example in another terminal.
        for folder in dict.fromkeys([agent.default_folder(), agent.current_folder()])
        for name in agent.watched
    ]
    go_folder = os.environ.get("GOPATH", "").split(os.pathsep)[0]
    of_go = [str(Path(go_folder, "bin"))] if go_folder else []
    return list(dict.fromkeys([*WATCHED, *of_go, *of_agents]))


def watched_since(before: Snapshot) -> list[str]:
    """Return what the first snapshot of a session has watched, so that both can be compared."""
    if before.watched is not None:
        return before.watched
    codex_folders = dict.fromkeys(["~/.codex", before.codex_folder or "~/.codex"])
    of_codex = [f"{folder}/{name}" for folder in codex_folders for name in _FIRST_CODEX_FILES]
    return [*_FIRST_WATCHED, *_FIRST_AGENT_FILES, *of_codex]


def collect(store: Store, watched: Iterable[str] = WATCHED) -> dict[str, Item]:
    items: dict[str, Item] = {}
    for name in watched:
        items |= _collect_one(name, store)
    return items


def _collect_one(name: str, store: Store) -> dict[str, Item]:
    items: dict[str, Item] = {}
    root = Path(name).expanduser()
    for path in _files_in(root, items):
        item = describe(path, store)
        if item is not None:
            items[short_name(path)] = item
        if len(items) > _MAX_FILES:
            # A link may lead to a huge folder, and hooks must stay fast.
            reason = f"more than {_MAX_FILES} files"
            return {short_name(root): {"link": None, "unreadable": reason, "too_many": True}}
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
        items[short_name(Path(error.filename))] = {"link": None, "unreadable": error.strerror}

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
            kept = [Path(folder, name) for name in files if name not in _IGNORED_FILES]
            yield from (*kept, *links)


def _is_folder(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False  # describe() will report it as unreadable.
