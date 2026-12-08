"""Add or remove GenZ in the Cursor user hooks file.

Existing hooks are kept. The first run saves a backup next to hooks.json.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import genz

EXTENSION_ID = "minitouch.genz"

BACKUP_NAME = "hooks.json.genz-backup"


def hooks_path() -> Path:
    return Path.home() / ".cursor" / "hooks.json"


def command_line() -> str:
    python = Path(sys.executable)
    script = Path(__file__).resolve().parent / "genz.py"

    def quote(path: Path) -> str:
        text = str(path)
        if any(char in text for char in " \t"):
            return f'"{text}"'
        return text

    return f"{quote(python)} -u {quote(script)}"


def is_genz_command(command: object) -> bool:
    text = str(command or "")
    return "genz.py" in text and "monitor.py" not in text


def upsert(entries: list, command: str) -> list:
    kept = []
    for item in entries:
        if isinstance(item, dict) and is_genz_command(item.get("command")):
            continue
        kept.append(item)
    kept.append({"command": command, "timeout": 20})
    return kept


def strip(entries: list) -> list:
    return [
        item
        for item in entries
        if not (isinstance(item, dict) and is_genz_command(item.get("command")))
    ]


def merge_hooks(data: dict, command: str) -> dict:
    if not isinstance(data, dict):
        raise ValueError("hooks.json must be a JSON object")
    data["version"] = data.get("version") or 1
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("hooks.json field 'hooks' must be an object")
    for event in genz.HOOK_EVENTS:
        entries = hooks.get(event, [])
        if not isinstance(entries, list):
            raise ValueError(f"hooks.{event} must be a list")
        hooks[event] = upsert(entries, command)
    return data


def remove_hooks(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("hooks.json must be a JSON object")
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return data
    for event in list(hooks):
        entries = hooks.get(event)
        if isinstance(entries, list):
            hooks[event] = strip(entries)
    return data


def load_hooks(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "hooks": {}}
    loaded = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(loaded, dict):
        raise ValueError("hooks.json must be a JSON object")
    return loaded


def save_hooks(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2) + "\n"
    backup = path.with_name(BACKUP_NAME)
    if path.exists() and not backup.exists():
        backup.write_bytes(path.read_bytes())
        print(f"backup: {backup}")
    path.write_text(text, encoding="utf-8")


def cursor_executable() -> str | None:
    local = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Programs"
        / "cursor"
        / "resources"
        / "app"
        / "bin"
        / "cursor.cmd"
    )
    if local.is_file():
        return str(local)
    return shutil.which("cursor") or shutil.which("cursor.cmd")


def build_vsix(destination: Path) -> None:
    extension = Path(__file__).resolve().parent / "extension"
    content_types = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="json" ContentType="application/json"/>
  <Default Extension="js" ContentType="application/javascript"/>
  <Default Extension="vsixmanifest" ContentType="text/xml"/>
</Types>
"""
    manifest = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id="genz" Version="0.1.0" Publisher="minitouch"/>
    <DisplayName>GenZ</DisplayName>
    <Description xml:space="preserve">Opens a parkour video in Cursor's built-in browser while the agent works.</Description>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
  </Assets>
</PackageManifest>
"""
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("extension.vsixmanifest", manifest)
        archive.write(extension / "package.json", "extension/package.json")
        archive.write(extension / "extension.js", "extension/extension.js")


def install_extension() -> None:
    cursor = cursor_executable()
    if not cursor:
        print("Cursor's command was not found, so the browser extension was not installed.")
        return
    with tempfile.TemporaryDirectory() as temporary:
        vsix = Path(temporary) / "genz.vsix"
        build_vsix(vsix)
        result = subprocess.run(
            [cursor, "--install-extension", str(vsix), "--force"],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode != 0:
        print(result.stderr.strip() or "extension install failed")
        return
    print("Installed the GenZ extension. Reload Cursor once so it can open the Browser tab.")


def uninstall_extension() -> None:
    cursor = cursor_executable()
    if not cursor:
        return
    result = subprocess.run(
        [cursor, "--uninstall-extension", EXTENSION_ID],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode != 0 and result.stderr.strip():
        print(result.stderr.strip())


def write_user_config() -> None:
    destination = genz.genz_home() / "config.json"
    if destination.exists():
        print(f"config already exists: {destination}")
        return
    example = Path(__file__).resolve().parent / "config.example.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"config: {destination}")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    removing = "--uninstall" in args
    path = hooks_path()
    try:
        data = load_hooks(path)
        if removing:
            updated = remove_hooks(data)
        else:
            updated = merge_hooks(data, command_line())
        save_hooks(path, updated)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"install failed: {exc}", file=sys.stderr)
        return 1
    if removing:
        uninstall_extension()
        print(f"removed GenZ hooks from {path}")
        print("other hooks were left in place")
        return 0
    write_user_config()
    install_extension()
    print(f"installed into {path}")
    print(command_line())
    print("Reload Cursor once. After that, a prompt that runs longer than the delay opens a Browser tab.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
