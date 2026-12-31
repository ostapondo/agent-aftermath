// Load a plugin like OpenCode 2 does, play the given steps, and print what the plugin tells the agent.
import { appendFileSync } from "node:fs";

const [plugin, steps] = process.argv.slice(2);
const sessions = {
  ses_main: { id: "ses_main", location: { directory: process.cwd() } },
  ses_sub: { id: "ses_sub", parentID: "ses_main", location: { directory: process.cwd() } },
  ses_deep: { id: "ses_deep", parentID: "ses_sub", location: { directory: process.cwd() } },
};
const hooks = {};
const hook = (domain) => async (name, callback) => {
  hooks[`${domain}.${name}`] = callback;
};
const messages = [];
const { setup, server } = (await import(plugin)).default;
await server(); // All that OpenCode 1 calls. It would show an error if this were missing.
await setup({
  tool: { hook: hook("tool") },
  session: {
    hook: hook("session"),
    get: async ({ sessionID }) => sessions[sessionID],
    synthetic: async (message) => messages.push(message),
  },
});
for (const { hook, changes, ...event } of JSON.parse(steps)) {
  await hooks[hook](event);
  if (changes) appendFileSync(changes, "x"); // What the tool does.
}
console.log(JSON.stringify(messages));
