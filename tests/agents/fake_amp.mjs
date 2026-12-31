// Load a plugin like Amp does, play the given steps, and print what the plugin answers to each.
import { appendFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";

const [plugin, steps] = process.argv.slice(2);
const parents = { "T-sub": "T-main", "T-deep": "T-sub" };
const handlers = {};
(await import(plugin)).default({
  system: { workspaceRoot: pathToFileURL(process.cwd()) },
  helpers: {
    shellCommandFromToolCall: ({ tool, input }) =>
      tool === "shell_command" ? { command: input.command } : null,
    filesModifiedByToolCall: ({ tool, input }) =>
      tool === "edit_file" ? [pathToFileURL(input.path)] : null,
    filePathFromURI: (uri) => fileURLToPath(uri),
  },
  on: (event, handler) => {
    handlers[event] = handler;
  },
});
const answers = [];
for (const { on, changes, ...event } of JSON.parse(steps)) {
  if (changes) appendFileSync(changes, "x"); // What the tool has done.
  const { id } = event.thread;
  const thread = { id, parentThreadID: async () => parents[id] ?? null };
  answers.push((await handlers[on](event, { thread })) ?? null);
}
console.log(JSON.stringify(answers));
