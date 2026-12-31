"""Take a snapshot by asking every source for its current state."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from aftermath.collectors import autostart, docker, files, packages, processes, worktrees
from aftermath.models import CollectorError, Item, ProgramNotFoundError, Snapshot
from aftermath.storage import Store


def take_snapshot(store: Store, session_id: str, before: Snapshot | None = None) -> Snapshot:
    """Read all sources at the same time; one that fails does not stop the others.

    Pass the first snapshot of the session to look at the same places again.
    """
    codex_folder = before.codex_folder if before else str(files.codex_folder())
    snapshot = Snapshot(created_at=time.time(), codex_folder=codex_folder)
    sources: dict[str, Callable[[], dict[str, Item]]] = {
        "files": lambda: files.collect(store, files.watched(codex_folder)),
        "autostart": lambda: autostart.collect(store),
        "processes": lambda: processes.collect(
            session_id, outer_ids=store.session(session_id).load("nested") or ()
        ),
        "docker": docker.collect_containers,
        "docker volumes": docker.collect_volumes,
        "worktrees": lambda: _collect_worktrees(snapshot, before),
        **{name: manager.collect for name, manager in packages.MANAGERS.items()},
    }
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
    snapshot.repository = before.repository if before else worktrees.find_repository()
    if snapshot.repository is None:
        return {}
    return worktrees.collect(
        snapshot.repository, known=before.sources.get("worktrees", {}) if before else {}
    )
