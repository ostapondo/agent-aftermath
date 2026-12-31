import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aftermath.cli import app
from aftermath.collectors import take_snapshot
from aftermath.compare import unreadable_sources
from aftermath.storage import Store

CONTAINER = ["db", "abc", "postgres:17", "running", "0.0.0.0:5432->5432/tcp"]


def test_forgotten_container_and_volume_are_reported(home: Path) -> None:
    runner = CliRunner()
    runner.invoke(app, ["snap"])
    (home / "fake/docker-ps").write_text(json.dumps(CONTAINER) + "\n")
    (home / "fake/docker-volume").write_text('["data", "local"]\n')

    result = runner.invoke(app, ["check"])

    assert result.exit_code == 1
    assert "docker: added db [postgres:17] running, ports 0.0.0.0:5432->5432/tcp" in result.output
    assert "docker volumes: added data" in result.output
    assert "docker stop db && docker rm db" in runner.invoke(app, ["undo"]).output


@pytest.mark.parametrize(
    "error",
    [
        "Cannot connect to the Docker daemon at unix:///var/run/docker.sock.",
        "failed to connect to the docker API at unix:///var/run/docker.sock",
    ],
)
def test_docker_that_is_off_is_no_problem(home: Path, store: Store, error: str) -> None:
    (home / "fake/docker-error").write_text(error)
    off = take_snapshot(store, "test")
    (home / "fake/docker-error").unlink()
    on = take_snapshot(store, "test", off)

    assert unreadable_sources(off, off) == {}
    assert "docker" in unreadable_sources(off, on)


@pytest.mark.parametrize(
    "error",
    ["permission denied while trying to connect to the Docker daemon socket", "invalid config"],
)
def test_docker_that_fails_is_reported(home: Path, store: Store, error: str) -> None:
    (home / "fake/docker-error").write_text(error)

    assert "docker" in take_snapshot(store, "test").unavailable


def test_unknown_docker_output_is_reported(home: Path, store: Store) -> None:
    (home / "fake/docker-ps").write_text('["abc"]\n')

    assert "docker" in take_snapshot(store, "test").unavailable
