const vscode = require("vscode");
const fs = require("fs");
const os = require("os");
const path = require("path");

const UI_FILE = path.join(os.homedir(), ".genz", "ui.json");
const LOG_FILE = path.join(os.homedir(), ".genz", "extension.log");
const FRESH_MS = 15000;

let lastNonce = 0;

function log(message) {
  try {
    fs.mkdirSync(path.dirname(LOG_FILE), { recursive: true });
    fs.appendFileSync(LOG_FILE, new Date().toISOString() + " " + message + "\n");
  } catch (err) {
    console.error(err);
  }
}

function readRequest() {
  try {
    const stat = fs.statSync(UI_FILE);
    const request = JSON.parse(fs.readFileSync(UI_FILE, "utf8"));
    if (!request || typeof request !== "object") {
      return null;
    }
    request.mtimeMs = stat.mtimeMs;
    return request;
  } catch (err) {
    return null;
  }
}

async function apply(request) {
  if (!request || request.nonce === lastNonce) {
    return;
  }
  lastNonce = request.nonce;
  if (Date.now() - request.mtimeMs > FRESH_MS) {
    return;
  }
  const browserId = request.browserId || "genz";
  if (request.action === "open" && request.url) {
    log("open " + browserId);
    await vscode.commands.executeCommand("workbench.action.openBrowserEditor", {
      url: request.url,
      browserId,
      preserveFocus: false,
      inactive: false,
    });
    return;
  }
  if (request.action === "close") {
    log("close " + browserId);
    const result = await vscode.commands.executeCommand("cursor.browserView.closeTab", browserId);
    if (!result || result.success !== true) {
      await closeOwnedTab(browserId);
    }
  }
}

async function closeOwnedTab(browserId) {
  for (const group of vscode.window.tabGroups.all) {
    for (const tab of group.tabs) {
      const uri = tab.input && tab.input.uri;
      const owned =
        uri &&
        uri.scheme === "cursor-browser" &&
        String(uri.path || "").indexOf(browserId) !== -1;
      if (owned) {
        await vscode.window.tabGroups.close(tab);
        log("closed editor tab " + browserId);
      }
    }
  }
}

function activate(context) {
  const timer = setInterval(() => {
    apply(readRequest()).catch((err) => log(String(err && err.stack ? err.stack : err)));
  }, 400);
  context.subscriptions.push({ dispose: () => clearInterval(timer) });
  apply(readRequest()).catch((err) => log(String(err && err.stack ? err.stack : err)));
  log("listening");
}

function deactivate() {}

module.exports = { activate, deactivate };
