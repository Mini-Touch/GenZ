import { spawn } from "node:child_process";

const python = "__GENZ_PYTHON__";
const script = "__GENZ_SCRIPT__";

function send(hookEventName: string): void {
  const child = spawn(python, ["-u", script], {
    stdio: ["pipe", "ignore", "ignore"],
    windowsHide: true,
  });
  child.on("error", () => {});
  child.stdin.on("error", () => {});
  child.stdin.end(JSON.stringify({ hook_event_name: hookEventName, session_id: "pi" }));
}

export default function (pi: { on: (event: string, handler: () => void) => void }): void {
  pi.on("input", () => {
    send("UserPromptSubmit");
  });
  pi.on("tool_call", () => {
    send("PreToolUse");
  });
  pi.on("agent_settled", () => {
    send("Stop");
  });
  pi.on("session_shutdown", () => {
    send("SessionEnd");
  });
}
