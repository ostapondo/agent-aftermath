import pytest

from aftermath import report, undo
from aftermath.models import Change, Item
from aftermath.storage import Store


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


def test_package_named_crontab_is_not_the_crontab() -> None:
    package = Change("npm", "crontab", "added", None, {"version": "1"})
    crontab = Change("autostart", "crontab", "added", None, {"sha256": "x"})

    assert undo.command_for(package) == "npm uninstall -g crontab"
    assert undo.command_for(crontab) == "crontab -e"


def test_agent_hears_about_the_work_of_others_and_broken_sources() -> None:
    other = Change("npm", "eslint", "added", None, {"version": "9"})

    lines = report.for_agent([], {"brew": "it failed"}, [other]).splitlines()

    assert lines == [
        "Another agent probably changed these. Leave them alone if it was not you:",
        "- npm: added eslint 9",
        "These sources could not be checked, so tell the user about them:",
        "- brew: it failed",
    ]


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ({"backup": True}, {"backup": True}, "changed again"),
        ({"link": "x"}, None, "a link without a file"),
        ({"sha256": "x", "secret": True, "backup": False}, None, "looks secret"),
        ({"sha256": "x", "secret": False, "backup": False}, None, "too large"),
        ({"sha256": "x", "backup": True, "link": "x"}, None, "symbolic link"),
        ({"sha256": "x", "backup": True, "link": None}, None, None),
    ],
)
def test_undo_explains_what_stops_it(
    store: Store, before: Item, after: Item | None, expected: str | None
) -> None:
    lost = Change("files", "~/.zshrc", "changed" if after else "removed", before, after)

    reason = undo.obstacle(lost)

    if expected is None:
        assert reason is None
    else:
        assert reason and expected in reason
        with pytest.raises(undo.UndoError, match=expected):
            undo.undo(lost, store, store.session("x"))
