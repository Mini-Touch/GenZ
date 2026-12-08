import { spawn } from "node:child_process";

const python = "__GENZ_PYTHON__";
const script = "__GENZ_SCRIPT__";
const seen = new Set();

function send(hookEventName, sessionId) {
  const child = spawn(python, ["-u", script], {
    stdio: ["pipe", "ignore", "ignore"],
    windowsHide: true,
  });
  child.on("error", () => {});
  child.stdin.on("error", () => {});
  child.stdin.end(
    JSON.stringify({
      hook_event_name: hookEventName,
      session_id: sessionId || "opencode",
    })
  );
}

function handle(event) {
  const props = event && event.properties ? event.properties : {};
  const info = props.info || {};
  const session = props.sessionID || info.sessionID || "opencode";
  if (event.type === "message.updated") {
    if (info.role !== "user") {
      return;
    }
    const id = info.id || "";
    if (id && seen.has(id)) {
      return;
    }
    if (id) {
      seen.add(id);
    }
    send("UserPromptSubmit", session);
    return;
  }
  if (event.type === "tool.execute.before") {
    send("PreToolUse", session);
    return;
  }
  const status = props.status && (props.status.type || props.status);
  const finished =
    event.type === "session.idle" ||
    event.type === "session.execution.succeeded" ||
    event.type === "session.execution.failed" ||
    event.type === "session.execution.interrupted" ||
    (event.type === "session.status" && status === "idle");
  if (finished) {
    send("Stop", session);
  }
}

export const GenZ = async () => ({
  event: async ({ event }) => {
    handle(event);
  },
});

export default {
  id: "genz",
  async setup() {
    return {
      event: async ({ event }) => {
        handle(event);
      },
    };
  },
};
