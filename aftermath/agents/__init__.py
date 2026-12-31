"""The coding agents that can check themselves, each described in its own module."""

from aftermath.agents.agent import Agent
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.agents.codex import CODEX

AGENTS: dict[str, Agent] = {
    agent.id: agent
    for agent in (
        CLAUDE_CODE,
        CODEX,
    )
}
