"""The `aftermath` command."""

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated

import typer
from rich.console import Console

from aftermath import hook_settings, report, undo
from aftermath.agents import AGENTS
from aftermath.agents.agent import Agent
from aftermath.collectors import take_snapshot
from aftermath.compare import compare, unreadable_sources
from aftermath.leftovers import leftovers
from aftermath.models import Change, Snapshot
from aftermath.storage import SESSION_VARIABLE, Session, Store, nested_session

app = typer.Typer(
    help="git status for your computer after an AI coding agent.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)
# Names and commands must stay whole when they are copied or read by a script.
console = Console(soft_wrap=True)
errors = Console(stderr=True, soft_wrap=True)

SessionId = Annotated[str | None, typer.Argument(help="Session id. Default: the latest one.")]


@app.command()
def snap() -> None:
    """Remember the current state, to compare with it later."""
    store = Store()
    session = store.new_session()
    session.save_snapshot("before", take_snapshot(store, session.id))
    console.print(f"Saved {session.id}. Run `aftermath diff` after the agent finishes.")


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def run(context: typer.Context) -> None:
    """Run an agent and show what it left behind: aftermath run -- claude."""
    if not context.args:
        raise typer.BadParameter("add a command, for example: aftermath run -- claude")
    if shutil.which(context.args[0]) is None:
        # A session of an agent that never ran would hide the latest real one.
        errors.print(f"Cannot run {context.args[0]}: program not found", markup=False)
        raise typer.Exit(127)
    store = Store()
    session = store.new_session()
    before = take_snapshot(store, session.id)
    session.save_snapshot("before", before)

    exit_code = _run_agent(context.args, session.id)

    time.sleep(0.5)  # Give the agent's own helpers a moment to exit.
    after = take_snapshot(store, session.id, before)
    session.save_snapshot("after", after)
    console.rule(f"aftermath {session.id}")
    report.show(console, compare(before, after), unreadable_sources(before, after))
    raise typer.Exit(exit_code)


@app.command()
def diff(
    session_id: SessionId = None,
    patch: Annotated[bool, typer.Option(help="Also show the changed lines of files.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON for scripts.")] = False,
) -> None:
    """Show what changed during a session."""
    store = Store()
    session, before = _open(store, session_id)
    after = _saved_end_of(session, store) or take_snapshot(store, session.id, before)
    changes = compare(before, after, store.actions_inside(session, since=before.created_at))
    unreadable = unreadable_sources(before, after)
    if as_json:
        data = {"changes": [asdict(change) for change in changes], "unreadable": unreadable}
        typer.echo(json.dumps(data, indent=2))
        return
    report.show(console, changes, unreadable)
    for change in changes if patch else []:
        if text := report.patch(change, store):
            console.print(f"\n{text}", markup=False, highlight=False)


@app.command()
def check(session_id: SessionId = None) -> None:
    """Let an agent verify its cleanup. Exit code: 0 clean, 1 leftovers, 2 could not check."""
    store = Store()
    session, before = _open(store, session_id)
    now = take_snapshot(store, session.id, before)
    changes, possibly_others = leftovers(store, session, before, now)
    unreadable = unreadable_sources(before, now)
    typer.echo(report.for_agent(changes, unreadable, possibly_others))
    if changes:
        raise typer.Exit(1)
    if unreadable:
        raise typer.Exit(2)


@app.command("undo")
def undo_changes(
    session_id: SessionId = None,
    dry_run: Annotated[bool, typer.Option(help="Only show what would happen.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask about each file.")] = False,
) -> None:
    """Put files back, asking about each one. Current versions are kept in a trash folder."""
    if yes and session_id is None:
        # Several agents may be at work, and the latest session may belong to another one.
        raise typer.BadParameter("--yes needs a session id; see `aftermath list`")
    store = Store()
    session, before = _open(store, session_id)
    console.print(f"Session {session.id}", highlight=False)
    end = _saved_end_of(session, store)
    if end is None:
        if yes:
            raise typer.BadParameter("this session has not ended, so --yes may undo your own edits")
        console.print("This session has not ended, so your own later edits are listed too.")
    after = end or take_snapshot(store, session.id, before)
    failed = False
    for change in compare(before, after, store.actions_inside(session, since=before.created_at)):
        if undo.is_file(change):
            failed |= not _undo_file(change, store, session, dry_run=dry_run, ask=not yes)
        elif command := undo.command_for(change):
            console.print(f"By hand: {report.printable(command)}", markup=False)
    if failed:
        raise typer.Exit(1)


@app.command("list")
def list_sessions() -> None:
    """List saved sessions, newest first."""
    for session in Store().sessions():
        try:
            before = session.snapshot("before")
        except ValueError as error:
            errors.print(str(error), markup=False)
            continue
        if before:
            started = time.strftime("%Y-%m-%d %H:%M", time.localtime(before.created_at))
            console.print(f"{started}  {session.id}", highlight=False)


@app.command()
def install_hooks() -> None:
    """Make your agents check themselves automatically after every task."""
    if "uv/archive" in sys.executable or "/.cache/uv/" in sys.executable:
        raise typer.BadParameter("run `uv tool install agent-aftermath` first; uvx is temporary")
    found = [agent for agent in AGENTS.values() if agent.is_installed()]
    if not found:
        names = ", ".join(agent.name for agent in AGENTS.values())
        raise typer.BadParameter(f"found none of these agents on this computer: {names}")
    failed = False
    for agent in found:
        other = AGENTS.get(agent.uses_hooks_of or "")
        if other and hook_settings.are_installed(other):
            # With hooks of its own, it would check everything twice.
            if _edit_hooks(agent, hook_settings.remove):
                console.print(
                    f"{agent.name} uses the hooks of {other.name}, if {agent.uses_them_if}.",
                    markup=False,
                )
            else:
                failed = True
        elif _edit_hooks(agent, hook_settings.install):
            console.print(f"Hooks installed for {agent.name}. They work in new sessions.")
            if agent.after_install:
                console.print(agent.after_install)
        else:
            failed = True
    if failed:
        raise typer.Exit(2)


@app.command()
def remove_hooks() -> None:
    """Stop the automatic checks in all agents."""
    results = [_edit_hooks(agent, hook_settings.remove) for agent in AGENTS.values()]
    if not all(results):
        raise typer.Exit(2)
    console.print("Hooks removed.")
    for agent in AGENTS.values():
        if agent.after_remove and agent.is_installed():
            console.print(agent.after_remove)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            # File names on Linux may hold bytes that are not valid text.
            stream.reconfigure(errors="backslashreplace")
    app()


def _edit_hooks(agent: Agent, edit: Callable[[Agent], None]) -> bool:
    try:
        edit(agent)
    except hook_settings.SETTINGS_ERRORS as error:
        errors.print(f"Did not change {agent.hooks_path()}: {error}", markup=False)
        return False
    return True


def _run_agent(command: list[str], session_id: str) -> int:
    try:
        agent = subprocess.Popen(
            command, env={**os.environ, SESSION_VARIABLE: nested_session(session_id)}
        )
    except OSError as error:
        errors.print(f"Cannot run {command[0]}: {error.strerror}", markup=False)
        raise typer.Exit(127) from error
    # Ctrl+C is meant for the agent; we must survive it to write the report. This comes after
    # the start, because the agent would inherit the ignored signal.
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        code = agent.wait()
    finally:
        signal.signal(signal.SIGINT, previous)
    return code if code >= 0 else 128 - code


def _undo_file(change: Change, store: Store, session: Session, *, dry_run: bool, ask: bool) -> bool:
    """Return False if undoing the file failed."""
    name = report.printable(change.name)
    if undo.is_restored(change):
        # For example, through another link to the same file.
        if not dry_run:
            undo.forget(change, session)
        console.print(f"Already restored: {name}", markup=False)
        return True
    if reason := undo.obstacle(change):
        console.print(f"Skipped {name}: {reason}.", markup=False)
        return True
    question = f"{'Move to trash' if change.before is None else 'Restore'} {name}"
    if cause := report.cause(change):
        question += f" ({cause})"
    if dry_run:
        console.print(f"Would do: {question}", markup=False)
        return True
    if ask and not typer.confirm(f"{question}?"):
        return True
    try:
        undo.undo(change, store, session)
    except (undo.UndoError, OSError) as error:
        errors.print(f"Could not undo {name}: {error}", markup=False)
        return False
    console.print(f"Undone: {name}", markup=False)
    return True


def _open(store: Store, session_id: str | None) -> tuple[Session, Snapshot]:
    """Open the given session, the one this process runs in, or else the latest one."""
    session_id = session_id or os.environ.get(SESSION_VARIABLE, "").split("/")[-1]
    if not session_id:
        latest = next(iter(store.sessions()), None)
        if latest is None:
            raise typer.BadParameter("no sessions yet; start with `aftermath snap`")
        session_id = latest.id
    try:
        session = store.session(session_id)
        before = session.snapshot("before")
        for name in ("nested", "progress"):
            session.load(name)
        session.snapshot("after")  # Find out now whether it is damaged.
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    if before is None:
        raise typer.BadParameter(f"no session {session_id!r}; see `aftermath list`")
    return session, before


def _saved_end_of(session: Session, store: Store) -> Snapshot | None:
    """Return the state at the end of a session, or None if the agent has worked since."""
    after = session.snapshot("after")
    is_checked_by_hooks = session.load("progress") is not None
    if after and is_checked_by_hooks and store.actions_inside(session, since=after.created_at):
        return None
    return after
