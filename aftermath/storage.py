"""Keep snapshots and file backups on disk, readable only by the user."""

import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from aftermath.models import Snapshot

# Commands started by the agent inherit this variable, which proves where they came from.
# Nested sessions are joined with "/", for example when `aftermath run` starts Claude Code
# with hooks: a process of the inner session belongs to the outer one too.
SESSION_VARIABLE = "AFTERMATH_SESSION"


def write_atomic(path: Path, content: bytes, mode: int = 0o600) -> None:
    """Replace a file in one step, so that a crash never leaves it half-written."""
    # mkdir(parents=True) would leave the upper folders open to other users.
    for folder in reversed([path.parent, *path.parent.parents]):
        if not folder.exists():
            folder.mkdir(mode=0o700, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".aftermath-")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
        Path(temporary).chmod(mode)
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def nested_session(session_id: str) -> str:
    """Return the variable's value for a session that starts inside the current one."""
    outer = os.environ.get(SESSION_VARIABLE, "").split("/")
    return "/".join([*(name for name in outer if name and name != session_id), session_id])


class Session:
    """One agent session: the state before it, the state after it, and what the agent did."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.id = folder.name

    def save(self, name: str, data: Any) -> None:
        write_atomic(self.folder / f"{name}.json", json.dumps(data).encode())

    def load(self, name: str) -> Any:
        path = self.folder / f"{name}.json"
        try:
            return json.loads(path.read_text()) if path.exists() else None
        except ValueError as error:
            raise ValueError(f"session {self.id} is damaged: cannot read {path.name}") from error

    def save_snapshot(self, name: Literal["before", "after"], snapshot: Snapshot) -> None:
        self.save(name, asdict(snapshot))

    def snapshot(self, name: Literal["before", "after"]) -> Snapshot | None:
        data = self.load(name)
        try:
            return Snapshot(**data) if data else None
        except TypeError as error:  # For example, a newer version has saved it.
            raise ValueError(f"session {self.id} is damaged: cannot use {name}.json") from error

    def log_action(self, action: str) -> None:
        descriptor = os.open(
            self.folder / "actions.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600
        )
        with os.fdopen(descriptor, "a") as file:
            file.write(json.dumps([time.time(), action]) + "\n")

    def actions(self, since: float = 0) -> list[str]:
        return [action for _, action in self.timed_actions(since)]

    def timed_actions(self, since: float) -> list[tuple[float, str]]:
        path = self.folder / "actions.jsonl"
        if not path.exists():
            return []
        actions = []
        for line in path.read_text().splitlines():
            # A full disk or a crash may leave a half-written line.
            with suppress(ValueError):
                moment, action = json.loads(line)
                if moment >= since:
                    actions.append((moment, action))
        return actions

    def is_inside(self, session_id: str) -> bool:
        """Tell whether this session was started from within another one."""
        try:
            return session_id in (self.load("nested") or [])
        except ValueError:
            return False  # A damaged session must not stop the work with the others.


class Store:
    def __init__(self) -> None:
        default = Path.home() / ".local/state/aftermath"
        self.root = Path(os.environ.get("AFTERMATH_STORE") or default)

    def new_session(self) -> Session:
        return self.session(f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}")

    def session(self, session_id: str) -> Session:
        # The id becomes a folder name, so it must not be able to leave the store.
        if not re.fullmatch(r"[A-Za-z0-9][\w-]*", session_id):
            raise ValueError(f"invalid session id: {session_id!r}")
        return Session(self.root / "sessions" / session_id)

    def sessions(self) -> list[Session]:
        files = (self.root / "sessions").glob("*/before.json")
        newest_first = sorted(files, key=lambda file: file.stat().st_mtime_ns, reverse=True)
        return [Session(file.parent) for file in newest_first]

    def actions_inside(self, session: Session, since: float) -> list[str]:
        """Return what was done in a session and in those started from within it, oldest first."""
        inner = [other for other in self.sessions() if other.is_inside(session.id)]
        others = [other for other in inner if other.id != session.id]
        timed = [action for each in (session, *others) for action in each.timed_actions(since)]
        return [action for _, action in sorted(timed)]

    def add_backup(self, content: bytes) -> str:
        """Store file content once and return its SHA-256, which is also its name."""
        digest = hashlib.sha256(content).hexdigest()
        path = self.root / "backups" / digest
        # Only the size is compared, because this runs for every file in every check.
        if not path.exists() or path.stat().st_size != len(content):
            write_atomic(path, content)
        return digest

    def backup(self, digest: str) -> bytes:
        content = (self.root / "backups" / digest).read_bytes()
        if hashlib.sha256(content).hexdigest() != digest:
            raise OSError("the stored copy is damaged")
        return content
