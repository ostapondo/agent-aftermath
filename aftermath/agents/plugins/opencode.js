
const CHANGING_TOOLS = ["shell", "edit", "write"];
const PATCHED_FILE = /^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$/gm;

/** Name a tool like Claude Code does. Tools that only read are no evidence and left out. */
function describe({ tool, info, input }) {
  const server = info?.options?.namespace;
  if (server) return { tool_name: `mcp__${server}__${info.name}`, tool_input: input };
  if (CHANGING_TOOLS.includes(tool)) return { tool_name: tool, tool_input: input };
  if (tool === "patch") {
    // The rest of a patch is file content.
    const path = [...input.patchText.matchAll(PATCHED_FILE)].map((match) => match[1]);
    return { tool_name: tool, tool_input: { path } };
  }
}

async function setup(ctx) {
  // What a sub-agent does belongs to the session of the user.
  async function mainSession(sessionID) {
    const session = await ctx.session.get({ sessionID });
    return session.parentID ? mainSession(session.parentID) : session;
  }

  await ctx.session.hook(
    "prompt",
    quietly(async ({ sessionID }) => {
      const session = await mainSession(sessionID);
      start(session.id, session.location.directory); // Not awaited: only tools have to wait.
    }),
  );

  await ctx.tool.hook(
    "execute.before",
    quietly(async (event) => {
      const session = await mainSession(event.sessionID);
      await start(session.id, session.location.directory);
      const tool = describe(event);
      if (tool) await report("PreToolUse", session.id, session.location.directory, tool);
    }),
  );

  // Runs before a session goes idle. A message added here keeps it working. aftermath does not
  // know the sessions of sub-agents, so it never asks them anything.
  await ctx.session.hook(
    "experimental.idle",
    quietly(async ({ sessionID, background }) => {
      // Sub-agents still use what they made. This runs again when they are done.
      if (background.some((work) => work.kind === "subagent" && work.sessionID === sessionID)) return;
      const session = await ctx.session.get({ sessionID });
      const request = await report("Stop", sessionID, session.location.directory);
      const description = "aftermath found something left behind";
      if (request) await ctx.session.synthetic({ sessionID, text: request, description });
    }),
  );
}

// OpenCode 1 only calls server(), and would show an error without it.
export default { id: "aftermath", setup, server: async () => ({}) };
