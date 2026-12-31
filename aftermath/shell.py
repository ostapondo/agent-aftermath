"""Run the read-only commands that list what is installed."""

import os
import shutil
import subprocess
from pathlib import Path

from aftermath.models import CollectorError, ProgramNotFoundError
from aftermath.secrets import redact

_TIMEOUT_SECONDS = 20
# Listing packages must never trigger an update or a network request.
_QUIET = {
    "HOMEBREW_NO_AUTO_UPDATE": "1",
    "NO_UPDATE_NOTIFIER": "1",
    # Corepack would download the version of pnpm that the project asks for.
    "COREPACK_ENABLE_PROJECT_SPEC": "0",
    "COREPACK_ENABLE_NETWORK": "0",
    "LC_ALL": "C",
}


# Hooks may start with a shorter PATH than the user's terminal.
_USUAL_FOLDERS = (
    "/opt/homebrew/bin",
    "/home/linuxbrew/.linuxbrew/bin",
    "/usr/local/bin",
    "~/.local/bin",
    "~/.cargo/bin",
)


def run(*command: str) -> subprocess.CompletedProcess[str]:
    folders = [str(Path(folder).expanduser()) for folder in _USUAL_FOLDERS]
    path = os.pathsep.join([os.environ.get("PATH", os.defpath), *folders])
    program = shutil.which(command[0], path=path)
    if program is None:
        raise ProgramNotFoundError(command[0])
    try:
        return subprocess.run(
            [program, *command[1:]],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **_QUIET, "PATH": path},
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CollectorError(f"{command[0]} failed: {error}") from error


def error_text(result: subprocess.CompletedProcess[str]) -> str:
    """Return the start of an error message, which may quote settings with passwords."""
    return redact(result.stderr.strip())[:200]
