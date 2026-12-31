
/** Name a tool like Claude Code does. Tools that only read are no evidence and left out. */
function describe(event, helpers) {
  const shell = helpers.shellCommandFromToolCall(event);
  if (shell) return { tool_name: event.tool, tool_input: { command: shell.command } };
  const files = helpers.filesModifiedByToolCall(event);
  if (files) {
    return { tool_name: event.tool, tool_input: { path: files.map(helpers.filePathFromURI) } };
  }
  if (event.tool.startsWith("mcp__")) return { tool_name: event.tool, tool_input: event.input };
}

export default function (amp) {
  const folder = () => {
    const root = amp.system.workspaceRoot;
    return root ? amp.helpers.filePathFromURI(root) : undefined;
  };
  // What a sub-agent does belongs to the thread of the user. Amp only tells the direct parent, but
  // that one has started earlier, so its main thread is known.
  const mainThreads = new Map();
  async function mainThread(thread) {
    if (!mainThreads.has(thread.id)) {
      const parent = await thread.parentThreadID();
      mainThreads.set(thread.id, parent ? (mainThreads.get(parent) ?? parent) : thread.id);
    }
    return mainThreads.get(thread.id);
  }

  const onStart = quietly(async (thread) => start(await mainThread(thread), folder()));
  amp.on("agent.start", async (_event, { thread }) => {
    await onStart(thread); // Amp waits for this, so no tool runs before the snapshot.
    return {};
  });

  // Not tool.call, which would have to answer whether the tool may run.
  amp.on(
    "tool.result",
    quietly(async (event, { thread }) => {
      const tool = describe(event, amp.helpers);
      if (tool) await report("PostToolUse", await mainThread(thread), folder(), tool);
    }),
  );

  // aftermath does not know the threads of sub-agents, so it never asks them anything.
  amp.on(
    "agent.end",
    quietly(async ({ thread, status }) => {
      if (status !== "done") return; // Stopped by the user or an error.
      const request = await report("Stop", thread.id, folder());
      if (request) return { action: "continue", userMessage: request };
    }),
  );
}
