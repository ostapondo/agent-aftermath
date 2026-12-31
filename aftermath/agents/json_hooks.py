"""Hooks in the JSON format of Claude Code, which many agents share.

{"hooks": {"<event>": [{"matcher": "<tools>", "hooks": [{"type": "command", "command": "..."}]}]}}
"""

import json
import re
from typing import Any

_OUR_COMMAND = re.compile(r" -m aftermath\.hooks(?: [a-z-]+)?$")


def is_ours(command: str) -> bool:
    return bool(_OUR_COMMAND.search(command))


def add(
    text: str, events: dict[str, str | None], command: str, *, timeout: int | None = None
) -> str:
    settings = parse(text)
    ours = {event: _group(tools, command, timeout) for event, tools in events.items()}
    installed = settings.get("hooks") or {}
    if all(group in installed.get(event, []) for event, group in ours.items()):
        return text  # Codex approves hooks by position, so nothing is moved without need.
    settings = _without_ours(settings)
    hooks = settings.setdefault("hooks", {})
    for event, group in ours.items():
        hooks.setdefault(event, []).append(group)
    return dump(settings)


def remove(text: str) -> str:
    settings = parse(text)
    cleaned = _without_ours(settings)
    return text if cleaned == settings else dump(cleaned)


def remove_from_own_file(text: str) -> str:
    """Like remove(), for a file that we made: it goes away unless the user has added something."""
    cleaned = remove(text)
    return cleaned if cleaned == text or parse(cleaned) else ""


def parse(text: str) -> dict[str, Any]:
    try:
        settings = json.loads(text or "{}")
    except json.JSONDecodeError as error:
        if text.startswith(("//", "/*"), error.pos):
            # Some agents allow comments, but writing the file again would lose them.
            raise ValueError("it has comments; remove them and try again") from error
        raise
    if not isinstance(settings, dict):
        raise ValueError("expected a JSON object")
    return settings


def dump(settings: dict[str, Any]) -> str:
    return json.dumps(settings, indent=2, ensure_ascii=False) + "\n"


def _group(tools: str | None, command: str, timeout: int | None) -> dict[str, Any]:
    hook = {"type": "command", "command": command, **({"timeout": timeout} if timeout else {})}
    group: dict[str, Any] = {"hooks": [hook]}
    return {**group, "matcher": tools} if tools else group


def _without_ours(settings: dict[str, Any]) -> dict[str, Any]:
    events = {}
    for event, groups in (settings.get("hooks") or {}).items():
        if not groups or not isinstance(groups, list):
            events[event] = groups  # Some agents keep switches next to the events.
            continue
        cleaned = [(group, _without_our_commands(group)) for group in groups]
        # Only groups that we emptied are dropped.
        if remaining := [new for old, new in cleaned if new == old or new["hooks"]]:
            events[event] = remaining
    others = {key: value for key, value in settings.items() if key != "hooks"}
    return {**others, "hooks": events} if events else others


def _without_our_commands(group: dict[str, Any]) -> dict[str, Any]:
    """Keep the user's own hooks, even when they share a group with ours."""
    if isinstance(group, str) or "hooks" not in group:
        return group
    return {**group, "hooks": [h for h in group["hooks"] if not is_ours(h.get("command", ""))]}
