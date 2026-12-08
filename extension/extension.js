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
  if ((request.action === "open" || request.action === "signin") && request.url) {
    log(request.action + " " + browserId);
    await vscode.commands.executeCommand("workbench.action.openBrowserEditor", {
      url: request.url,
      browserId,
      preserveFocus: false,
      inactive: false,
    });
    return;
  }
  if (request.action === "close") {
    if (isHeld()) {
      log("held for youtube sign-in");
      return;
    }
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

const SIGNIN_URL =
  "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F";

function holdFile() {
  return path.join(os.homedir(), ".genz", "hold.json");
}

function isHeld() {
  try {
    return JSON.parse(fs.readFileSync(holdFile(), "utf8")).hold === true;
  } catch (err) {
    return false;
  }
}

function setHold(hold) {
  fs.mkdirSync(path.dirname(holdFile()), { recursive: true });
  fs.writeFileSync(holdFile(), JSON.stringify({ hold: hold }));
}

async function openSignIn() {
  setHold(true);
  await vscode.commands.executeCommand("workbench.action.openBrowserEditor", {
    url: SIGNIN_URL,
    browserId: "genz",
    preserveFocus: false,
    inactive: false,
  });
}

function activate(context) {
  context.subscriptions.push(
    vscode.commands.registerCommand("genz.signIn", async () => {
      await openSignIn();
      vscode.window.showInformationMessage(
        "Sign in to YouTube in the Browser tab. GenZ keeps this login. When you finish, run GenZ: Done signing in."
      );
    })
  );
  context.subscriptions.push(
    vscode.commands.registerCommand("genz.signInDone", async () => {
      setHold(false);
      await vscode.commands.executeCommand("cursor.browserView.closeTab", "genz");
      vscode.window.showInformationMessage("YouTube sign-in saved. The next long prompt can play a video.");
    })
  );
  const timer = setInterval(() => {
    apply(readRequest()).catch((err) => log(String(err && err.stack ? err.stack : err)));
  }, 400);
  context.subscriptions.push({ dispose: () => clearInterval(timer) });
  apply(readRequest()).catch((err) => log(String(err && err.stack ? err.stack : err)));
  log("listening");
}

function deactivate() {}

module.exports = { activate, deactivate };
