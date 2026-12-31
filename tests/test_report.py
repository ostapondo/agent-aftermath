import pytest

from aftermath import report, undo
from aftermath.models import Change


def process(pid: int, *, from_agent: bool) -> Change:
    item = {"pid": pid, "command": "node x.js", "ports": [80], "from_agent": from_agent}
    return Change("processes", str(pid), "added", None, item)


def test_unmarked_process_is_not_blamed_on_the_agent() -> None:
    lines = report.for_agent([process(1, from_agent=True), process(2, from_agent=False)], {})

    assert lines.splitlines() == [
        "These things changed outside the project since the session started:",
        "- processes: added node x.js :80 (pid 1) (started by the agent)",
        "Clean up what you left behind by accident. For what the user asked for, tell the user",
        "that it stays and why. Do not touch anything that you did not create or change.",
        "It is not known who started these. Stop only what you started yourself:",
        "- node x.js :80 (pid 2)",
    ]
    assert report.cause(process(2, from_agent=False)) == "not known who started it"


def test_undo_suggests_to_stop_only_processes_of_the_agent() -> None:
    assert undo.command_for(process(1, from_agent=True)) == "kill 1"
    assert undo.command_for(process(2, from_agent=False)) is None


@pytest.mark.parametrize(
    ("source", "name", "expected"),
    [
        ("files", "~/.zshrc", True),
        ("autostart", "~/Library/LaunchAgents/a.plist", True),
        ("autostart", "crontab", False),
        ("worktrees", "/tmp/fix", False),
    ],
)
def test_undo_knows_what_is_a_file(source: str, name: str, *, expected: bool) -> None:
    assert undo.is_file(Change(source, name, "added", None, {})) == expected
