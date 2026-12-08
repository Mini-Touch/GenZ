# GenZ

GenZ opens a YouTube parkour video in Cursor's built-in browser while the agent is working, then closes that tab when the agent stops.

Short replies never open a tab. The video uses the Browser tab already inside Cursor. It does not open Edge, Chrome, or any other window.

## What you need

- Windows
- Python 3.10 or newer
- Cursor

## Install

```powershell
git clone https://github.com/Mini-Touch/GenZ.git
cd GenZ
py -3 install.py
```

Then reload Cursor once (Command Palette → Developer: Reload Window).

The installer does two things:

- Adds GenZ to `%USERPROFILE%\.cursor\hooks.json`. Hooks you already have stay there. The first run saves a copy as `hooks.json.genz-backup` in that same folder.
- Installs a small extension, `minitouch.genz`. That extension is what opens and closes the Browser tab. The hook only tells it when.

## Try it

Send the agent a task that takes longer than 10 seconds. A parkour video should open in a Browser tab. When the agent stops, that tab closes.

If you hit Stop, or the turn ends, the tab closes too. If you close the tab yourself, GenZ leaves it closed until the next prompt.

## Sign in to YouTube

The Browser tab starts signed out. Sign in once and GenZ keeps that login in Cursor's browser profile.

1. Reload Cursor after install.
2. Open the Command Palette and run **GenZ: Sign in to YouTube**.
3. Sign in. GenZ will not close this tab while you do that.
4. Run **GenZ: Done signing in**.

The same two steps from a terminal are `py -3 genz.py --signin` and `py -3 genz.py --signin-done`. That also opens a separate saved window for the other tools below. Sign in there too if you use them. Cursor's browser and that saved window do not share one login.

## Pi, OpenCode, Codex, Claude Code, and Antigravity

`install.py` connects the same open-while-working, close-when-stopped behavior to each tool it can find a home for:

| Tool | What gets installed |
| --- | --- |
| Cursor | `~/.cursor/hooks.json` and the GenZ extension |
| Claude Code | `~/.claude/settings.json` |
| Codex | `~/.codex/hooks.json` |
| Antigravity | `~/.gemini/config/hooks.json` |
| Pi | `~/.pi/agent/extensions/genz.ts` |
| OpenCode | `~/.config/opencode/plugins/genz.js` and `plugin/genz.js` |

Those tools do not have Cursor's Browser tab. They open YouTube in a small window that uses the saved profile `%USERPROFILE%\.genz\browser-profile`. Signing in there once is remembered the next time a video opens.

After installing, trust the new hook if the tool asks. In Codex that is `/hooks`. Restart Pi or OpenCode so they load the new file. Hooks you already had are left in place.

## Settings

The installer creates `%USERPROFILE%\.genz\config.json` if it is not there. Edit that file. You do not need to reinstall after a change.

```json
{
  "delay_seconds": 10,
  "muted": true,
  "stale_seconds": 1200,
  "videos": [
    {"id": "85z7jqGAGcc", "title": "Minecraft parkour, 2 hours", "start_max": 180}
  ]
}
```

| Field | Meaning |
| --- | --- |
| `delay_seconds` | How long the agent must keep working before the video opens. `0` opens it immediately. |
| `muted` | Start silenced so YouTube is allowed to autoplay. `false` asks for sound. YouTube may still start muted until you click the video once. |
| `stale_seconds` | If no hook arrives for this long, close the tab anyway. Default is 20 minutes. |
| `videos` | YouTube video ids. GenZ picks one at random each time the tab opens. |
| `start_max` | On a video, start at a random second from `0` up to this. Use `0` to always start at the beginning. |

The built-in list is four long Minecraft parkour videos with no commentary. Any YouTube id works. A rooftop run, Mirror's Edge, or another parkour clip is just another id in this list.

## How it hooks into Cursor

| Event | What GenZ does |
| --- | --- |
| `beforeSubmitPrompt` | Start the clock for that chat |
| `preToolUse`, `subagentStart` | Keep the clock running, including after you approve a command |
| `stop`, `sessionEnd` | Close the Browser tab when nothing is still working |

GenZ closes on `stop`, which is the end of the agent loop. It does not close on `afterAgentResponse`, because that event also fires in the middle of a long tool run.

The hook process returns immediately and prints only a small JSON result. A background helper does the waiting, so the agent is not held up. The helper writes `%USERPROFILE%\.genz\ui.json`. The extension reads that file and calls Cursor's built-in browser (`Open Browser` / `workbench.action.openBrowserEditor`). If two chats are working, the tab stays open until both have stopped.

GenZ does not read your prompt text. The log in `%USERPROFILE%\.genz\genz.log` records event names and video ids.

## Commands

```powershell
py -3 genz.py --check
py -3 genz.py --close
py -3 install.py --uninstall
```

`--check` reports whether the extension is installed, and the current delay. `--close` closes a video that got stuck. `--uninstall` removes the GenZ hooks, the extension, and the Pi and OpenCode files. Other hooks stay in place. The YouTube profile under `%USERPROFILE%\.genz` is left on disk, so the login stays until you delete that folder.

## If it does not open

- The agent finished in under `delay_seconds`. That is intentional.
- Cursor was not reloaded after install. Reload the window, then send another long prompt.
- The first launch can show YouTube's cookie page inside the Browser tab. Accept it once.
- The Hooks output channel (View → Output → Hooks) shows whether Cursor ran the command. GenZ's own log is `%USERPROFILE%\.genz\genz.log`, and the extension log is `%USERPROFILE%\.genz\extension.log`.

## Tests

```powershell
py -3 -m unittest discover -s tests
```

## Contributors

- [Mini-Touch](https://github.com/Mini-Touch) — project owner
- Grok 4.7 — wrote the hook, the Cursor extension, and the installers for the other coding agents

## License

MIT. The videos stay on YouTube. This project only opens them.
