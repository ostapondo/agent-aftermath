"""Add our hooks to the settings of an agent, and remove them again."""

import shlex
import shutil
import sys
import time
from pathlib import Path

from aftermath.agents.agent import Agent
from aftermath.storage import Store, write_atomic

# What reading or changing settings of an unexpected form may raise.
SETTINGS_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError)


def install(agent: Agent) -> None:
    path = agent.hooks_path()
    old = _read(path)
    new = agent.add_hooks(old, agent.events, _command(agent))
    if new != old:
        _write(path, new)


def remove(agent: Agent) -> None:
    path = agent.hooks_path()
    old = _read(path)
    if "aftermath.hooks" not in old:
        return  # Settings that have comments or are broken are no problem then.
    new = agent.remove_hooks(old)
    if new == old:
        return
    if new:
        _write(path, new)
    else:
        _move_to_trash(path)
        _remove_own_folders(agent)


def are_installed(agent: Agent) -> bool:
    try:
        text = _read(agent.hooks_path())
        return agent.remove_hooks(text) != text
    except SETTINGS_ERRORS:
        return False  # An agent cannot use such settings either.


def _command(agent: Agent) -> str:
    # The full path to Python makes the hooks work whatever PATH the agent has.
    # -E and -P stop Python from importing files of the project that the agent works in.
    command = f"{shlex.quote(sys.executable)} -EP -m aftermath.hooks"
    return f"{command} {agent.id}" if agent.id_in_command else command


def _read(path: Path) -> str:
    # Not read_text(), which would change the line endings of the whole file.
    return path.read_bytes().decode() if path.exists() else ""


def _write(path: Path, text: str) -> None:
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    write_atomic(path, text.encode(), mode)


def _move_to_trash(path: Path) -> None:
    trash = Store().root / "trash" / str(time.time_ns()) / path.name
    trash.parent.mkdir(parents=True, mode=0o700)
    shutil.move(path, trash)


def _remove_own_folders(agent: Agent) -> None:
    """Remove the empty folders that are named after us, such as that of a plugin."""
    for folder in Path(agent.hooks_file).parents:
        if "aftermath" not in folder.parts:
            return
        try:
            (agent.current_folder() / folder).rmdir()
        except OSError:
            return  # It is a link, or something else is in it.
