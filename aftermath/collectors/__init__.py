"""Take a snapshot by asking every source for its current state."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aftermath.collectors import (
    autostart,
    docker,
    downloads,
    files,
    packages,
    processes,
    python_packages,
    worktrees,
)
from aftermath.models import CollectorError, Item, ProgramNotFoundError, Snapshot
from aftermath.storage import Store

# What version 0.0.1 looked at.
_FIRST_SOURCES = (
    "files",
    "autostart",
    "processes",
    "docker",
    "docker volumes",
    "worktrees",
    "brew",
    "brew cask",
    "npm",
    "pnpm",
    "uv",
    "pipx",
    "cargo",
)


def take_snapshot(store: Store, session_id: str, before: Snapshot | None = None) -> Snapshot:
    """Read all sources at the same time; one that fails does not stop the others.

    Pass the first snapshot of the session to look at the same places again.
    """
    watched = files.watched_since(before) if before else files.watched()
    snapshot = Snapshot(created_at=time.time(), watched=watched)
    sources: dict[str, Callable[[], dict[str, Item]]] = {
        "files": lambda: files.collect(store, watched),
        "autostart": lambda: autostart.collect(store),
        "processes": lambda: processes.collect(
            session_id, outer_ids=store.session(session_id).load("nested") or ()
        ),
        "docker": docker.collect_containers,
        "docker volumes": docker.collect_volumes,
        "worktrees": lambda: _collect_worktrees(snapshot, before),
        "pip": python_packages.collect,
        "downloads": downloads.collect,
        **{name: manager.collect for name, manager in packages.MANAGERS.items()},
    }
    if before:
        # A source that a newer version has added would look like a program that has just appeared.
        known = before.known_sources or _FIRST_SOURCES
        sources = {name: collect for name, collect in sources.items() if name in known}
    snapshot.known_sources = list(sources)
    with ThreadPoolExecutor() as pool:
        running = {name: pool.submit(collect) for name, collect in sources.items()}
    for name, result in running.items():
        try:
            snapshot.sources[name] = result.result()
        except ProgramNotFoundError:
            continue  # Left out, so that compare() can tell "not found" from "no packages".
        except (CollectorError, OSError) as error:
            snapshot.unavailable[name] = str(error)
    return snapshot


def _collect_worktrees(snapshot: Snapshot, before: Snapshot | None) -> dict[str, Item]:
    snapshot.folder = before.folder if before else str(Path.cwd())
    snapshot.repository = before.repository if before else None
    if snapshot.repository is None and snapshot.folder:
        snapshot.repository = worktrees.find_repository(snapshot.folder)
    if snapshot.repository is None:
        return {}
    return worktrees.collect(
        snapshot.repository, known=before.sources.get("worktrees", {}) if before else {}
    )
