from functools import partial

from aftermath.agents import plugin_file
from aftermath.agents.agent import Agent

OPENCODE = Agent(
    id="opencode",
    name="OpenCode",
    folder="~/.config/opencode",
    folder_variable="OPENCODE_CONFIG_DIR",
    watched=("opencode.json", "opencode.jsonc", "AGENTS.md", "plugins/aftermath.js"),
    hooks_file="plugins/aftermath.js",
    events={},
    add_hooks=partial(plugin_file.add, "opencode.js"),
    remove_hooks=plugin_file.remove,
)
