"""Hooks in a file where each event directly lists its commands.

{"version": 1, "hooks": {"<event>": [{"matcher": "<tools>", "type": "command", "command": "..."}]}}
"""

from typing import Any

from aftermath.agents.json_hooks import dump, is_ours, parse

# The first look at the computer may take longer than some agents wait by default.
_TIMEOUT_SECONDS = 60


def add(text: str, events: dict[str, str | None], command: str) -> str:
    settings = parse(text) or {"version": 1}
    ours = {event: _entry(tools, command) for event, tools in events.items()}
    installed = settings.get("hooks") or {}
    if all(entry in installed.get(event, []) for event, entry in ours.items()):
        return text
    hooks = _without_ours(installed)
    for event, entry in ours.items():
        hooks.setdefault(event, []).append(entry)
    return dump({**settings, "hooks": hooks})


def remove(text: str) -> str:
    settings = parse(text)
    installed = settings.get("hooks") or {}
    hooks = _without_ours(installed)
    if hooks == installed:
        return text
    others = {key: value for key, value in settings.items() if key != "hooks"}
    if hooks:
        return dump({**others, "hooks": hooks})
    return "" if others == {"version": 1} else dump(others)


def _entry(tools: str | None, command: str) -> dict[str, Any]:
    entry = {"type": "command", "command": command, "timeout": _TIMEOUT_SECONDS}
    return {**entry, "matcher": tools} if tools else entry


def _without_ours(hooks: dict[str, Any]) -> dict[str, Any]:
    cleaned = {
        event: [entry for entry in entries if not is_ours(entry.get("command", ""))]
        for event, entries in hooks.items()
    }
    # Only lists that we emptied are dropped.
    return {event: entries for event, entries in cleaned.items() if entries or not hooks[event]}
