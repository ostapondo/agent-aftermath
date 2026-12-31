"""Track processes that the agent started or that listen on a port."""

import shlex
from collections.abc import Collection

import psutil

from aftermath.models import Item
from aftermath.secrets import redact
from aftermath.storage import SESSION_VARIABLE

# On macOS, psutil raises SystemError if a process ends while it is being read.
_UNREADABLE = (psutil.Error, OSError, SystemError)


def collect(session_id: str, outer_ids: Collection[str] = ()) -> dict[str, Item]:
    """List processes. Outer ids name the sessions that this one was started in."""
    this_process = psutil.Process()
    own_family = {this_process.pid, *(parent.pid for parent in this_process.parents())}
    agent = _running_agent(this_process, session_id)
    user = this_process.username()  # Unlike $USER, it cannot be wrong.
    items = {}
    for process in psutil.process_iter(["username"]):
        if process.info["username"] != user or process.pid in own_family:
            continue
        try:
            item = _describe(process, session_id, outer_ids)
            # What a running agent started, such as an MCP server, ends together with it. But with
            # an open port it may be a server that the agent forgot to stop.
            if item and (item["ports"] or agent not in process.parents()):
                # The start time tells apart two processes that got the same id.
                items[f"{process.pid}@{int(process.create_time())}"] = item
        except _UNREADABLE:
            continue  # The process has ended, or macOS protects it.
    return items


def _running_agent(this_process: psutil.Process, session_id: str) -> psutil.Process:
    """Return the agent that we run in, or this process, which also starts programs."""
    marked = [parent for parent in this_process.parents() if session_id in _sessions_of(parent)]
    return marked[-1] if marked else this_process  # From the nearest to the furthest.


def _describe(process: psutil.Process, session_id: str, outer_ids: Collection[str]) -> Item | None:
    owners = _sessions_of(process)
    # Codex cannot mark its commands, so they carry only the ids of the outer sessions.
    is_ours = session_id in owners or set(owners) <= set(outer_ids)
    if not is_ours:
        return None  # Another agent, working at the same time, answers for this process.
    connections = process.net_connections("tcp")
    ports = sorted({c.laddr.port for c in connections if c.status == psutil.CONN_LISTEN})
    if not owners and not ports:
        return None
    return {
        "pid": process.pid,
        "command": redact(shlex.join(process.cmdline())) or process.name(),
        "ports": ports,
        "started_at": process.create_time(),
        "from_agent": session_id in owners,
    }


def _sessions_of(process: psutil.Process) -> list[str]:
    try:
        value = process.environ().get(SESSION_VARIABLE)
        return value.split("/") if value else []
    except _UNREADABLE:
        return []  # macOS hides the environment of its own programs.
