"""Track Docker containers and volumes, which keep existing after the agent is gone."""

import json

from aftermath import shell
from aftermath.models import CollectorError, Item, ProgramNotFoundError


def collect_containers() -> dict[str, Item]:
    """List all containers, also the stopped ones."""
    rows = _list("ps", "--all", fields=("Names", "ID", "Image", "State", "Ports"))
    return {
        row["Names"]: {
            "id": row["ID"],
            "image": row["Image"],
            "state": row["State"],
            "ports": row["Ports"],
        }
        for row in rows
    }


def collect_volumes() -> dict[str, Item]:
    rows = _list("volume", "ls", fields=("Name", "Driver"))
    return {row["Name"]: {"driver": row["Driver"]} for row in rows}


def _list(*arguments: str, fields: tuple[str, ...]) -> list[dict[str, str]]:
    # Asking for everything with "{{json .}}" would make Docker measure every container.
    template = ",".join(f"{{{{json .{field}}}}}" for field in fields)
    result = shell.run("docker", *arguments, "--format", f"[{template}]")
    if result.returncode != 0:
        error = shell.error_text(result)
        # Docker is often installed but not started, and then there is nothing to look at.
        is_off = "docker daemon" in error.lower() or "docker api" in error.lower()
        if is_off and "permission denied" not in error.lower():
            raise ProgramNotFoundError("docker")
        raise CollectorError(f"docker failed: {error}")
    try:
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        return [dict(zip(fields, row, strict=True)) for row in rows]
    except (ValueError, TypeError) as error:
        raise CollectorError("cannot read docker output") from error
