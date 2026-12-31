"""The coding agents that can check themselves, each described in its own module."""

from aftermath.agents.agent import Agent
from aftermath.agents.amp import AMP
from aftermath.agents.antigravity_cli import ANTIGRAVITY_CLI
from aftermath.agents.claude_code import CLAUDE_CODE
from aftermath.agents.codex import CODEX
from aftermath.agents.copilot_cli import COPILOT_CLI
from aftermath.agents.cursor import CURSOR
from aftermath.agents.devin_cli import DEVIN_CLI
from aftermath.agents.factory_droid import FACTORY_DROID
from aftermath.agents.gemini_cli import GEMINI_CLI
from aftermath.agents.goose import GOOSE
from aftermath.agents.grok_build import GROK_BUILD
from aftermath.agents.kimi_code import KIMI_CODE
from aftermath.agents.kiro_cli import KIRO_CLI
from aftermath.agents.opencode import OPENCODE
from aftermath.agents.qwen_code import QWEN_CODE

AGENTS: dict[str, Agent] = {
    agent.id: agent
    for agent in (
        CLAUDE_CODE,
        CODEX,
        QWEN_CODE,
        FACTORY_DROID,
        GEMINI_CLI,
        OPENCODE,
        AMP,
        ANTIGRAVITY_CLI,
        KIMI_CODE,
        GOOSE,
        KIRO_CLI,
        COPILOT_CLI,
        CURSOR,
        GROK_BUILD,
        DEVIN_CLI,
    )
}
