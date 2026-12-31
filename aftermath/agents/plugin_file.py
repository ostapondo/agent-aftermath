"""Hooks for agents that run plugins instead of commands: a small plugin that runs our command."""

import json
import shlex
from pathlib import Path

_PLUGINS = Path(__file__).parent / "plugins"
# How we recognize our files in the settings of users, so it must never change.
_FIRST_WORDS = "// Written by agent-aftermath"


def add(plugin: str, text: str, events: dict[str, str | None], command: str) -> str:
    """Return the whole file. The plugin itself knows its events."""
    if text and not _is_ours(text):
        raise ValueError("this file is not from aftermath")
    code = "".join((_PLUGINS / name).read_text() for name in ("shared.js", plugin))
    return code.replace("COMMAND = []", f"COMMAND = {json.dumps(shlex.split(command))}", 1)


def remove(text: str) -> str:
    return "" if _is_ours(text) else text


def _is_ours(text: str) -> bool:
    return text.startswith(_FIRST_WORDS)
