"""Data shared by every part of the tool."""

from dataclasses import dataclass, field
from typing import Any, Literal

# One tracked thing as plain JSON data. Its keys depend on the source:
#   files, autostart  link, sha256, mode, secret, backup
#                     (only link if the target is missing; link and unreadable if reading failed)
#   crontab           sha256
#   processes         pid, command, ports, started_at, from_agent
#   packages          version, path (only npm)
#   pip               version, python
#   downloads         nothing
#   docker            id, image, state, ports
#   docker volumes    driver
#   worktrees         branch, uncommitted
Item = dict[str, Any]
Kind = Literal["added", "changed", "removed"]


class ProgramNotFoundError(Exception):
    """A program is not installed, not on the PATH, or its service is not running."""


class CollectorError(Exception):
    """A source could not be read, so nothing can be said about its changes."""


@dataclass
class Snapshot:
    created_at: float
    # {"npm": {"eslint": {"version": "9.0.0"}}}
    sources: dict[str, dict[str, Item]] = field(default_factory=dict)
    # Sources that could not be read, with the reason.
    unavailable: dict[str, str] = field(default_factory=dict)
    # The git folder of the project, if it has one.
    repository: str | None = None
    # Where the session started. A project may become a repository only during the session.
    folder: str | None = None
    # A later version may watch more files, and those would look like new ones in this session.
    watched: list[str] | None = None
    # The same for sources. Version 0.0.1 did not save it.
    known_sources: list[str] | None = None
    # Version 0.0.1 saved this instead of the watched files.
    codex_folder: str | None = None


@dataclass(frozen=True)
class Change:
    source: str
    name: str
    kind: Kind
    before: Item | None
    after: Item | None
    # Where the agent has mentioned it last, and when.
    evidence: str | None = None
    mentioned_at: float = 0

    @property
    def key(self) -> str:
        name = self.name
        if self.source == "processes" and self.after:
            # Something that restarts all the time must not look new each time.
            name = f"{self.after['command']} {self.after['ports']}"
        return f"{self.source}:{self.kind}:{name}"

    @property
    def digest(self) -> str | None:
        """Tell two states of the same thing apart."""
        after = self.after or {}
        return after.get("sha256") or after.get("version")
