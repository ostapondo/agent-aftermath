// Written by agent-aftermath, so that this agent checks what it left behind on your computer.
// `aftermath remove-hooks` removes this file. `aftermath install-hooks` overwrites it.
import { execFile } from "node:child_process";

const COMMAND = [];

// Trouble in here must never disturb the agent, so nothing below throws or prints.
const quietly = (handler) => async (...values) => {
  try {
    return await handler(...values);
  } catch {}
};

/** Tell aftermath about a moment of the session. It may answer with a request to the agent. */
const report = quietly(async (event, session, folder, tool = {}) => {
  const [program, ...options] = COMMAND;
  const output = await new Promise((resolve, reject) => {
    const settings = { cwd: folder, timeout: 60_000, killSignal: "SIGKILL" };
    const hook = execFile(program, options, settings, (error, text) =>
      error ? reject(error) : resolve(text),
    );
    hook.stdin.on("error", () => {}); // It may end before it has read everything.
    hook.stdin.end(JSON.stringify({ hook_event_name: event, session_id: session, ...tool }));
  });
  return output ? JSON.parse(output).reason : undefined;
});

const asked = new Set();

/** Ask aftermath about the end of a task, but never twice in a row, so that no loop can start. */
async function requestAtStop(session, folder) {
  const stop_hook_active = asked.delete(session);
  const request = await report("Stop", session, folder, { stop_hook_active });
  if (request) asked.add(session);
  return request;
}

const started = new Map();

/** Remember the state before the first tool runs. Later calls wait for the same snapshot. */
function start(session, folder) {
  if (!started.has(session)) started.set(session, report("SessionStart", session, folder));
  return started.get(session);
}
