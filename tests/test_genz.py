import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import genz  # noqa: E402
import install  # noqa: E402


class LogicTests(unittest.TestCase):
    def test_short_wait_does_not_open(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "chat", 100.0)
        self.assertEqual(genz.decide(state, 105.0, 10), "wait")

    def test_opens_after_delay(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "chat", 100.0)
        self.assertEqual(genz.decide(state, 110.0, 10), "open")

    def test_refresh_does_not_reset_the_clock(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "chat", 100.0)
        genz.apply_activity(state, "chat", 109.0)
        self.assertEqual(state["sessions"]["chat"]["started"], 100.0)
        self.assertEqual(genz.decide(state, 110.0, 10), "open")

    def test_stop_one_of_two_chats_keeps_the_window(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "a", 100.0)
        genz.apply_activity(state, "b", 100.0)
        state["browser_open"] = True
        genz.apply_stop(state, "a")
        self.assertIn("b", state["sessions"])
        self.assertEqual(genz.decide(state, 200.0, 10), "hold")

    def test_stop_last_chat_closes(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "a", 100.0)
        genz.apply_stop(state, "a")
        self.assertEqual(genz.decide(state, 200.0, 10), "close")
        self.assertFalse(state["dismissed"])

    def test_dismissed_window_stays_closed(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "a", 100.0)
        state["dismissed"] = True
        self.assertEqual(genz.decide(state, 200.0, 10), "hold")

    def test_new_turn_clears_dismissed(self) -> None:
        state = genz.empty_state()
        state["dismissed"] = True
        genz.apply_activity(state, "a", 100.0)
        self.assertFalse(state["dismissed"])

    def test_stale_session_is_dropped(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "a", 100.0)
        genz.prune_stale(state, 100.0 + 1201, 1200)
        self.assertEqual(state["sessions"], {})

    def test_url_autoplays_muted(self) -> None:
        url = genz.build_url("85z7jqGAGcc", True, 12)
        self.assertIn("youtube.com/watch?v=85z7jqGAGcc", url)
        self.assertIn("autoplay=1", url)
        self.assertIn("mute=1", url)
        self.assertIn("start=12", url)

    def test_browser_request_goes_to_the_cursor_tab(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            previous = os.environ.get("GENZ_HOME")
            os.environ["GENZ_HOME"] = temporary
            os.environ.pop("GENZ_DISABLE_BROWSER", None)
            try:
                genz.request_browser("open", "https://www.youtube.com/watch?v=85z7jqGAGcc", "genz")
                payload = json.loads((Path(temporary) / "ui.json").read_text(encoding="utf-8"))
            finally:
                if previous is None:
                    os.environ.pop("GENZ_HOME", None)
                else:
                    os.environ["GENZ_HOME"] = previous
        self.assertEqual(payload["action"], "open")
        self.assertEqual(payload["browserId"], "genz")
        self.assertIn("youtube.com/watch", payload["url"])

    def test_stop_response_does_not_continue_the_agent(self) -> None:
        self.assertEqual(genz.hook_response("stop"), {})
        self.assertEqual(genz.hook_response("beforeSubmitPrompt"), {"continue": True})
        self.assertNotIn("permission", genz.hook_response("preToolUse"))

    def test_other_agents_use_the_saved_window(self) -> None:
        started = genz.prepare_event({"hook_event_name": "UserPromptSubmit", "session_id": "s"})
        self.assertEqual(started["hook_event_name"], "beforeSubmitPrompt")
        self.assertEqual(started["_player"], "system")
        stopped = genz.prepare_event({"hook_event_name": "Stop", "session_id": "s"})
        self.assertEqual(stopped["hook_event_name"], "stop")
        self.assertEqual(stopped["_player"], "system")
        antigravity = genz.prepare_event({"hook_event_name": "PreInvocation"})
        self.assertEqual(antigravity["hook_event_name"], "preToolUse")
        self.assertEqual(antigravity["_player"], "system")
        cursor = genz.prepare_event({"hook_event_name": "stop", "conversation_id": "c"})
        self.assertEqual(cursor["_player"], "cursor")

    def test_one_agent_stopping_leaves_the_other_open(self) -> None:
        state = genz.empty_state()
        genz.apply_activity(state, "cursor-chat", 1.0, "cursor")
        genz.apply_activity(state, "claude", 1.0, "system")
        before = genz.session_players(state)
        genz.apply_stop(state, "claude")
        self.assertEqual(before - genz.session_players(state), {"system"})
        self.assertIn("cursor-chat", state["sessions"])

    def test_sign_in_hold_does_not_close_the_browser(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            previous_home = os.environ.get("GENZ_HOME")
            previous_disable = os.environ.get("GENZ_DISABLE_BROWSER")
            os.environ["GENZ_HOME"] = temporary
            os.environ.pop("GENZ_DISABLE_BROWSER", None)
            try:
                genz.set_hold(True)
                genz.hide_players({"cursor"})
                self.assertFalse((Path(temporary) / "ui.json").exists())
                genz.set_hold(False)
                genz.hide_players({"cursor"})
                payload = json.loads((Path(temporary) / "ui.json").read_text(encoding="utf-8"))
            finally:
                if previous_home is None:
                    os.environ.pop("GENZ_HOME", None)
                else:
                    os.environ["GENZ_HOME"] = previous_home
                if previous_disable is None:
                    os.environ.pop("GENZ_DISABLE_BROWSER", None)
                else:
                    os.environ["GENZ_DISABLE_BROWSER"] = previous_disable
        self.assertEqual(payload["action"], "close")

    def test_claude_and_antigravity_hooks_keep_other_entries(self) -> None:
        settings = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo keep"}]}]}}
        merged = install.merge_grouped_hooks(json.loads(json.dumps(settings)), r"C:\GenZ\genz.py")
        self.assertEqual(merged["hooks"]["Stop"][0]["hooks"][0]["command"], "echo keep")
        self.assertIn("genz.py", merged["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"])
        removed = install.remove_grouped_hooks(json.loads(json.dumps(merged)))
        self.assertEqual(removed["hooks"]["Stop"], [{"hooks": [{"type": "command", "command": "echo keep"}]}])
        antigravity = {"safety-gate": {"PreToolUse": []}}
        merged_anti = install.merge_antigravity(antigravity, r"C:\GenZ\genz.py")
        self.assertIn("safety-gate", merged_anti)
        self.assertIn("PreInvocation", merged_anti["genz"])
        self.assertNotIn("genz", install.remove_antigravity(merged_anti))

    def test_infer_stop_without_event_name(self) -> None:
        event = genz.infer_event_name({"status": "completed", "loop_count": 0})
        self.assertEqual(event["hook_event_name"], "stop")

    def test_example_config_matches_builtin_videos(self) -> None:
        example = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [item["id"] for item in example["videos"]],
            [item["id"] for item in genz.DEFAULT_VIDEOS],
        )

    def test_installer_keeps_other_hooks(self) -> None:
        original = {
            "version": 1,
            "hooks": {
                "beforeSubmitPrompt": [{"command": "python -u monitor.py"}],
                "stop": [{"command": "python -u monitor.py"}],
            },
        }
        command = r"C:\Python\python.exe -u C:\GenZ\genz.py"
        once = install.merge_hooks(json.loads(json.dumps(original)), command)
        twice = install.merge_hooks(json.loads(json.dumps(once)), command)
        prompts = twice["hooks"]["beforeSubmitPrompt"]
        self.assertEqual(prompts[0]["command"], "python -u monitor.py")
        genz_commands = [item for item in prompts if "genz.py" in item["command"]]
        self.assertEqual(len(genz_commands), 1)
        self.assertEqual(genz_commands[0]["command"], command)
        self.assertIn("preToolUse", twice["hooks"])
        removed = install.remove_hooks(json.loads(json.dumps(twice)))
        self.assertEqual(removed["hooks"]["beforeSubmitPrompt"], [{"command": "python -u monitor.py"}])
        self.assertEqual(removed["hooks"]["stop"], [{"command": "python -u monitor.py"}])

    def test_vsix_contains_the_extension(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            vsix = Path(temporary) / "genz.vsix"
            install.build_vsix(vsix)
            with zipfile.ZipFile(vsix) as archive:
                names = set(archive.namelist())
        self.assertIn("extension/extension.js", names)
        self.assertIn("extension/package.json", names)
        self.assertIn("extension.vsixmanifest", names)


class ProcessTests(unittest.TestCase):
    def test_hook_starts_and_stops_without_opening_a_browser(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            env = os.environ.copy()
            env["GENZ_HOME"] = str(home)
            env["GENZ_DISABLE_BROWSER"] = "1"
            script = str(ROOT / "genz.py")

            def send(payload: dict) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, script],
                    input=json.dumps(payload),
                    text=True,
                    capture_output=True,
                    env=env,
                    timeout=20,
                    check=False,
                )

            started = send(
                {
                    "hook_event_name": "beforeSubmitPrompt",
                    "conversation_id": "chat-1",
                    "prompt": "secret-prompt-text",
                    "attachments": [],
                }
            )
            self.assertEqual(started.returncode, 0, started.stderr)
            self.assertEqual(json.loads(started.stdout), {"continue": True})

            deadline = time.time() + 8
            waiter = 0
            while time.time() < deadline:
                state = json.loads((home / "state.json").read_text(encoding="utf-8"))
                waiter = int(state.get("waiter_pid") or 0)
                if waiter and genz.pid_alive(waiter):
                    break
                time.sleep(0.1)
            self.assertTrue(waiter and genz.pid_alive(waiter), f"waiter did not stay up: {state}")

            stopped = send(
                {
                    "hook_event_name": "stop",
                    "conversation_id": "chat-1",
                    "status": "completed",
                    "loop_count": 0,
                }
            )
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            self.assertEqual(json.loads(stopped.stdout), {})

            deadline = time.time() + 8
            while time.time() < deadline:
                state = json.loads((home / "state.json").read_text(encoding="utf-8"))
                if not state["sessions"] and not genz.pid_alive(int(state.get("waiter_pid") or 0)):
                    break
                time.sleep(0.1)
            self.assertEqual(state["sessions"], {})
            self.assertFalse(genz.pid_alive(int(state.get("waiter_pid") or 0)))
            log_text = (home / "genz.log").read_text(encoding="utf-8")
            self.assertNotIn("secret-prompt-text", log_text)


if __name__ == "__main__":
    unittest.main()
