"""Run our plugins for real, in a small imitation of the agent."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from aftermath.agents.agent import Agent

# Found here, because tests run with a PATH of their own.
_PROGRAM = shutil.which("node") or shutil.which("bun")
needs_javascript = pytest.mark.skipif(_PROGRAM is None, reason="needs Node.js or Bun")


def play(agent: Agent, *steps: dict[str, Any]) -> list[Any]:
    """Let the installed plugin handle these events, and return what the agent got from it."""
    assert _PROGRAM
    # Outside of the agent, the ending has to say that this is a module.
    plugin = agent.hooks_path().with_suffix(".mjs")
    shutil.copy(agent.hooks_path(), plugin)
    fake = Path(__file__).with_name(f"fake_{agent.id}.mjs")
    result = subprocess.run(
        [_PROGRAM, fake, plugin, json.dumps(steps)], capture_output=True, text=True, timeout=60
    )
    plugin.unlink()
    assert (result.returncode, result.stderr) == (0, "")
    answers: list[Any] = json.loads(result.stdout)
    return answers
