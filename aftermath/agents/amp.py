from functools import partial

from aftermath.agents import plugin_file
from aftermath.agents.agent import Agent

AMP = Agent(
    id="amp",
    name="Amp",
    folder="~/.config/amp",
    watched=("settings.json", "settings.jsonc", "AGENTS.md", "plugins/aftermath.js"),
    hooks_file="plugins/aftermath.js",
    events={},
    add_hooks=partial(plugin_file.add, "amp.js"),
    remove_hooks=plugin_file.remove,
)
