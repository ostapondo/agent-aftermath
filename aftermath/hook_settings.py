"""Add our hooks to the settings of Claude Code and Codex, and remove them again."""

import json
import shlex
import sys
from pathlib import Path
from typing import Any, NamedTuple

from aftermath.collectors.files import codex_folder
from aftermath.hooks import CLAUDE_EVENTS, CODEX_EVENTS
from aftermath.storage import write_atomic

_MODULE = "aftermath.hooks"


class Agent(NamedTuple):
    name: str
    settings_file: Path
    events: dict[str, str | None]


def supported_agents() -> list[Agent]:
    return [
        Agent("Claude Code", Path.home() / ".claude/settings.json", CLAUDE_EVENTS),
        Agent("Codex", codex_folder() / "hooks.json", CODEX_EVENTS),
    ]


def install(settings_file: Path, events: dict[str, str | None] = CLAUDE_EVENTS) -> None:
    settings = _read(settings_file)
    ours = {event: _hook_group(tools) for event, tools in events.items()}
    installed = settings.get("hooks") or {}
    if all(group in installed.get(event, []) for event, group in ours.items()):
        return  # Codex approves hooks by position, so nothing is moved without need.
    settings = _without_our_hooks(settings)
    hooks = settings.setdefault("hooks", {})
    for event, group in ours.items():
        hooks.setdefault(event, []).append(group)
    _write(settings_file, settings)


def remove(settings_file: Path) -> None:
    settings = _read(settings_file)
    cleaned = _without_our_hooks(settings)
    if cleaned != settings:
        _write(settings_file, cleaned)


def _read(settings_file: Path) -> dict[str, Any]:
    if not settings_file.exists():
        return {}
    settings = json.loads(settings_file.read_text())
    if not isinstance(settings, dict):
        raise ValueError("expected a JSON object")
    return settings


def _write(settings_file: Path, settings: dict[str, Any]) -> None:
    mode = settings_file.stat().st_mode & 0o777 if settings_file.exists() else 0o600
    content = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
    # resolve() keeps the link when the settings live in a dotfiles repository.
    write_atomic(settings_file.resolve(), content.encode(), mode)


def _hook_group(tools: str | None) -> dict[str, Any]:
    # The full path to Python makes the hooks work whatever PATH the agent has.
    # -E and -P stop Python from importing files of the project that the agent works in.
    command = f"{shlex.quote(sys.executable)} -EP -m {_MODULE}"
    group: dict[str, Any] = {"hooks": [{"type": "command", "command": command}]}
    return {**group, "matcher": tools} if tools else group


def _without_our_hooks(settings: dict[str, Any]) -> dict[str, Any]:
    events = {}
    for event, groups in (settings.get("hooks") or {}).items():
        cleaned = [(group, _without_our_commands(group)) for group in groups]
        # Only groups that we emptied are dropped.
        if remaining := [new for old, new in cleaned if new == old or new["hooks"]]:
            events[event] = remaining
    others = {key: value for key, value in settings.items() if key != "hooks"}
    return {**others, "hooks": events} if events else others


def _without_our_commands(group: dict[str, Any]) -> dict[str, Any]:
    """Keep the user's own hooks, even when they share a group with ours."""
    if "hooks" not in group:
        return group
    hooks = [
        hook for hook in group["hooks"] if not hook.get("command", "").endswith(f" -m {_MODULE}")
    ]
    return {**group, "hooks": hooks}
