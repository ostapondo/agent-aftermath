"""Data shared by every part of the tool."""

from dataclasses import dataclass, field
from typing import Any, Literal

# One tracked thing as plain JSON data. Its keys depend on the source:
#   files, autostart  link, sha256, mode, secret, backup
#                     (only link if the target is missing; link and unreadable if reading failed)
#   crontab           sha256
#   processes         pid, command, ports, started_at, from_agent
#   packages          version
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
    # Codex may keep its settings outside ~/.codex.
    codex_folder: str | None = None


@dataclass(frozen=True)
class Change:
    source: str
    name: str
    kind: Kind
    before: Item | None
    after: Item | None
    # The agent's action that probably caused the change.
    evidence: str | None = None

    @property
    def key(self) -> str:
        """Identify the finding, so that it is reported to the agent only once."""
        key = f"{self.source}:{self.kind}:{self.name}"
        # Without evidence, an app that rewrites its own settings would be reported forever.
        return f"{key}:{(self.after or {}).get('sha256')}" if self.evidence else key
