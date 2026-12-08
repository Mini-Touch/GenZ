"""Open a YouTube parkour video while a Cursor agent is working.

Cursor runs this file as a user hook. The hook itself returns immediately.
A background helper waits out short replies, then asks the GenZ extension to
open the video in Cursor's built-in browser. The stop hook closes that tab.
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import time
import traceback
from pathlib import Path

HOOK_EVENTS = (
    "beforeSubmitPrompt",
    "preToolUse",
    "subagentStart",
    "stop",
    "sessionEnd",
)
ACTIVITY_EVENTS = {"beforeSubmitPrompt", "preToolUse", "subagentStart"}
CLEAR_EVENTS = {"stop", "sessionEnd"}

BROWSER_ID = "genz"

DEFAULT_VIDEOS = (
    {"id": "0c4KWfPhgWA", "title": "Minecraft parkour, 1 hour", "start_max": 180},
    {"id": "85z7jqGAGcc", "title": "Minecraft parkour, 2 hours", "start_max": 180},
    {"id": "n_Dv4JMiwK8", "title": "Relaxing Minecraft parkour", "start_max": 180},
    {"id": "wi8PMIPzZ94", "title": "Rainy Minecraft parkour, 2 hours", "start_max": 180},
)

HELP = """GenZ plays a YouTube parkour video while the Cursor agent works.

Install:  py -3 install.py
Check:    py -3 genz.py --check
Close:    py -3 genz.py --close
"""


def genz_home() -> Path:
    override = os.environ.get("GENZ_HOME")
    if override:
        return Path(override)
    return Path.home() / ".genz"


def log(message: str) -> None:
    try:
        home = genz_home()
        home.mkdir(parents=True, exist_ok=True)
        path = home / "genz.log"
        if path.exists() and path.stat().st_size > 200_000:
            path.write_bytes(path.read_bytes()[-100_000:])
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except OSError:
        pass


def log_exc() -> None:
    log(traceback.format_exc().rstrip().replace("\n", " | "))


def as_int(value: object, default: int) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def clamp_int(value: object, low: int, high: int, default: int) -> int:
    number = as_int(value, default)
    return max(low, min(high, number))


def valid_video_id(value: str) -> bool:
    if not 6 <= len(value) <= 32:
        return False
    return all(char.isalnum() or char in "_-" for char in value)


def default_config() -> dict:
    return {
        "delay_seconds": 10,
        "muted": True,
        "stale_seconds": 1200,
        "videos": [dict(item) for item in DEFAULT_VIDEOS],
    }


def load_config() -> dict:
    config = default_config()
    path = genz_home() / "config.json"
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"config unreadable: {exc}")
            loaded = None
        if isinstance(loaded, dict):
            for key in list(config):
                if key in loaded:
                    config[key] = loaded[key]
    config["delay_seconds"] = clamp_int(config["delay_seconds"], 0, 600, 10)
    config["stale_seconds"] = clamp_int(config["stale_seconds"], 60, 86400, 1200)
    config["muted"] = bool(config["muted"])
    videos = []
    for item in config["videos"] or []:
        if isinstance(item, str):
            item = {"id": item, "title": item}
        if not isinstance(item, dict):
            continue
        video_id = str(item.get("id") or "")
        if not valid_video_id(video_id):
            continue
        videos.append(
            {
                "id": video_id,
                "title": str(item.get("title") or video_id),
                "start_max": clamp_int(item.get("start_max", 180), 0, 7200, 180),
            }
        )
    config["videos"] = videos or [dict(item) for item in DEFAULT_VIDEOS]
    return config


def empty_state() -> dict:
    return {
        "sessions": {},
        "waiter_pid": 0,
        "browser_open": False,
        "browser_id": BROWSER_ID,
        "dismissed": False,
        "last_open_attempt": 0,
    }


def state_path() -> Path:
    return genz_home() / "state.json"


def read_state() -> dict:
    path = state_path()
    if not path.exists():
        return empty_state()
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty_state()
    if not isinstance(loaded, dict):
        return empty_state()
    state = empty_state()
    sessions = loaded.get("sessions")
    if isinstance(sessions, dict):
        state["sessions"] = sessions
    state["waiter_pid"] = as_int(loaded.get("waiter_pid"), 0)
    state["browser_id"] = str(loaded.get("browser_id") or BROWSER_ID)
    state["browser_open"] = bool(loaded.get("browser_open"))
    state["dismissed"] = bool(loaded.get("dismissed"))
    state["last_open_attempt"] = as_int(loaded.get("last_open_attempt"), 0)
    return state


def write_state(state: dict) -> None:
    home = genz_home()
    home.mkdir(parents=True, exist_ok=True)
    path = state_path()
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    os.replace(temporary, path)


class FileLock:
    """A short exclusive lock so overlapping hooks don't clobber state."""

    def __init__(self) -> None:
        self.path = genz_home() / "state.lock"
        self.fd: int | None = None

    def __enter__(self) -> FileLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.time() + 5
        while True:
            try:
                self.fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
                return self
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    age = 999
                if age > 8:
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                if time.time() > deadline:
                    self.fd = None
                    return self
                time.sleep(0.02)

    def __exit__(self, *exc: object) -> None:
        if self.fd is None:
            return
        try:
            os.close(self.fd)
        except OSError:
            pass
        try:
            self.path.unlink()
        except OSError:
            pass


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    process = kernel32.OpenProcess(0x1000, False, pid)
    if not process:
        return False
    code = wintypes.DWORD()
    ok = kernel32.GetExitCodeProcess(process, ctypes.byref(code))
    kernel32.CloseHandle(process)
    # 259 is STILL_ACTIVE.
    return bool(ok) and code.value == 259


def conversation_key(event: dict) -> str:
    for field in ("conversation_id", "session_id"):
        value = str(event.get(field) or "").strip()
        if value:
            return value
    return ""


def infer_event_name(event: dict) -> dict:
    if event.get("hook_event_name"):
        return event
    if "prompt" in event and "attachments" in event:
        event["hook_event_name"] = "beforeSubmitPrompt"
    elif event.get("status") in {"completed", "aborted", "error"} and "loop_count" in event:
        event["hook_event_name"] = "stop"
    elif event.get("reason") in {"completed", "aborted", "error", "window_close", "user_close"}:
        event["hook_event_name"] = "sessionEnd"
    elif event.get("subagent_type") and "task" in event and "status" not in event:
        event["hook_event_name"] = "subagentStart"
    elif event.get("tool_name") and "tool_input" in event and "tool_output" not in event:
        event["hook_event_name"] = "preToolUse"
    return event


def hook_response(event_name: str) -> dict:
    # beforeSubmitPrompt can block the prompt. Say continue explicitly.
    # Other events get an empty object so this hook does not allow or deny
    # a tool that another hook is trying to gate.
    if event_name == "beforeSubmitPrompt":
        return {"continue": True}
    return {}


def apply_activity(state: dict, key: str, now: float) -> bool:
    sessions = state["sessions"]
    created = key not in sessions
    if created:
        sessions[key] = {"started": now, "seen": now}
        if len(sessions) == 1:
            state["dismissed"] = False
    else:
        row = sessions.get(key)
        if not isinstance(row, dict):
            sessions[key] = {"started": now, "seen": now}
        else:
            row["seen"] = now
            row.setdefault("started", now)
    return created


def apply_stop(state: dict, key: str) -> None:
    sessions = state["sessions"]
    if key and key in sessions:
        del sessions[key]
    elif not key and len(sessions) == 1:
        sessions.clear()
    elif key and list(sessions.keys()) == ["default"]:
        sessions.clear()
    if not sessions:
        state["dismissed"] = False


def prune_stale(state: dict, now: float, stale_seconds: float) -> None:
    sessions = state["sessions"]
    stale = []
    for key, row in sessions.items():
        if not isinstance(row, dict):
            stale.append(key)
            continue
        seen = float(row.get("seen") or 0)
        if now - seen > stale_seconds:
            stale.append(key)
    for key in stale:
        del sessions[key]
        log(f"dropped stale session {key}")
    if not sessions:
        state["dismissed"] = False


def oldest_started(state: dict) -> float | None:
    times = []
    for row in state["sessions"].values():
        if isinstance(row, dict) and row.get("started") is not None:
            times.append(float(row["started"]))
    return min(times) if times else None


def decide(state: dict, now: float, delay_seconds: float) -> str:
    """What the waiter should do. open / wait / hold / close."""
    if not state["sessions"]:
        return "close"
    if state.get("dismissed") or state.get("browser_open"):
        return "hold"
    oldest = oldest_started(state)
    if oldest is None or now - oldest < delay_seconds:
        return "wait"
    if now - float(state.get("last_open_attempt") or 0) < 5:
        return "wait"
    return "open"


def build_url(video_id: str, muted: bool, start: int) -> str:
    mute = "1" if muted else "0"
    return (
        "https://www.youtube.com/watch?v="
        + video_id
        + "&autoplay=1&mute="
        + mute
        + "&start="
        + str(max(0, start))
    )


def choose_url(config: dict) -> str:
    video = random.choice(config["videos"])
    start_max = clamp_int(video.get("start_max", 180), 0, 7200, 180)
    start = random.randint(0, start_max) if start_max else 0
    log(f"opening {video['id']} at {start}s")
    return build_url(str(video["id"]), bool(config["muted"]), start)


def no_window_flag() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


def request_browser(action: str, url: str, browser_id: str) -> None:
    """Ask the GenZ extension to open or close Cursor's built-in browser."""
    if os.environ.get("GENZ_DISABLE_BROWSER") == "1":
        log("browser request skipped")
        return
    home = genz_home()
    home.mkdir(parents=True, exist_ok=True)
    path = home / "ui.json"
    temporary = path.with_suffix(".json.tmp")
    payload = {
        "action": action,
        "url": url,
        "browserId": browser_id,
        "nonce": time.time_ns(),
    }
    temporary.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(temporary, path)
    log(f"browser {action} {browser_id}")


def waiter_interpreter() -> str:
    current = Path(sys.executable)
    windowless = current.with_name("pythonw.exe")
    if windowless.exists():
        return str(windowless)
    return str(current)


def spawn_waiter() -> None:
    with FileLock():
        state = read_state()
        if pid_alive(int(state.get("waiter_pid") or 0)):
            return
        script = str(Path(__file__).resolve())
        try:
            proc = subprocess.Popen(
                [waiter_interpreter(), script, "--wait"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(genz_home()),
                close_fds=True,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | no_window_flag(),
            )
        except OSError as exc:
            log(f"waiter failed to start: {exc}")
            return
        state["waiter_pid"] = proc.pid
        write_state(state)
    log(f"waiter {proc.pid}")


def claim_waiter() -> bool:
    with FileLock():
        state = read_state()
        current = int(state.get("waiter_pid") or 0)
        if current and current != os.getpid() and pid_alive(current):
            return False
        state["waiter_pid"] = os.getpid()
        write_state(state)
    return True


def release_waiter() -> None:
    with FileLock():
        state = read_state()
        if int(state.get("waiter_pid") or 0) == os.getpid():
            state["waiter_pid"] = 0
            write_state(state)


def open_video() -> None:
    url = choose_url(load_config())
    with FileLock():
        state = read_state()
        if not state["sessions"]:
            return
        state["browser_open"] = True
        state["browser_id"] = BROWSER_ID
        state["dismissed"] = False
        write_state(state)
    request_browser("open", url, BROWSER_ID)


def close_video() -> None:
    with FileLock():
        state = read_state()
        opened = bool(state.get("browser_open"))
        browser_id = str(state.get("browser_id") or BROWSER_ID)
        state["browser_open"] = False
        write_state(state)
    if opened:
        request_browser("close", "", browser_id)


def tick() -> str:
    config = load_config()
    now = time.time()
    with FileLock():
        state = read_state()
        prune_stale(state, now, float(config["stale_seconds"]))
        if not state["sessions"]:
            write_state(state)
            return "exit"
        action = decide(state, now, float(config["delay_seconds"]))
        if action == "open":
            state["last_open_attempt"] = now
        write_state(state)
        return action


def run_waiter() -> None:
    if not claim_waiter():
        return
    try:
        while True:
            action = tick()
            if action == "exit":
                close_video()
                return
            if action == "open":
                open_video()
                continue
            time.sleep(0.4)
    finally:
        release_waiter()


def session_key(event: dict) -> str:
    key = conversation_key(event)
    return key or "default"


def handle_event(event: dict) -> None:
    name = str(event.get("hook_event_name") or "")
    if name not in ACTIVITY_EVENTS and name not in CLEAR_EVENTS:
        return
    key = session_key(event)
    now = time.time()
    spawn = False
    with FileLock():
        state = read_state()
        config = load_config()
        prune_stale(state, now, float(config["stale_seconds"]))
        if name in ACTIVITY_EVENTS:
            created = apply_activity(state, key, now)
            if created:
                log(f"active {name} {key}")
            spawn = not pid_alive(int(state.get("waiter_pid") or 0))
            write_state(state)
        else:
            apply_stop(state, key)
            log(f"{name} {key} sessions {len(state['sessions'])}")
            write_state(state)
            should_close = not state["sessions"]
            spawn = False
    if name in CLEAR_EVENTS and should_close:
        close_video()
        return
    if spawn:
        spawn_waiter()


def read_event() -> dict:
    raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace").strip()
    if not raw:
        return {}
    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            log("hook input was not json")
            return {}
        try:
            loaded = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            log("hook input was not json")
            return {}
    if not isinstance(loaded, dict):
        return {}
    return infer_event_name(loaded)


def emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, separators=(",", ":")))
    sys.stdout.write("\n")
    sys.stdout.flush()


def extension_installed() -> bool:
    root = Path.home() / ".cursor" / "extensions"
    if not root.is_dir():
        return False
    return any(item.name.startswith("minitouch.genz-") for item in root.iterdir())


def run_check() -> int:
    config = load_config()
    installed = extension_installed()
    print("cursor browser: built-in Browser tab")
    print(f"extension: {'installed' if installed else 'not installed'}")
    print(f"delay_seconds: {config['delay_seconds']}")
    print(f"muted: {str(bool(config['muted'])).lower()}")
    print(f"videos: {len(config['videos'])}")
    print(f"home: {genz_home()}")
    return 0 if installed else 1


def run_close() -> int:
    with FileLock():
        state = read_state()
        browser_id = str(state.get("browser_id") or BROWSER_ID)
        state["sessions"] = {}
        state["browser_open"] = False
        state["dismissed"] = False
        write_state(state)
    request_browser("close", "", browser_id)
    print("closed")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--wait" in args:
        try:
            run_waiter()
        except Exception:
            log_exc()
        return 0
    if "--close" in args:
        return run_close()
    if "--check" in args:
        return run_check()
    if not args and sys.stdin.isatty():
        print(HELP)
        return 0
    event_name = ""
    try:
        event = read_event()
        event_name = str(event.get("hook_event_name") or "")
        handle_event(event)
    except Exception:
        log_exc()
    emit(hook_response(event_name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
