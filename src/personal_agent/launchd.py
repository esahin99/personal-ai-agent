"""Keep `agent remind` running on a Mac with launchd: starts at login, restarts if it stops."""

from __future__ import annotations

import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = "com.personal-agent.reminders"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG = Path.home() / "Library" / "Logs" / "personal-agent-reminders.log"


def plist_for(repo: Path) -> dict:
    agent = Path(sys.executable).parent / "agent"
    return {
        "Label": LABEL,
        "ProgramArguments": [str(agent), "remind"],
        # The repo folder, so .env (Telegram token, chat id) is found.
        "WorkingDirectory": str(repo),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(LOG),
        "StandardErrorPath": str(LOG),
    }


def install(repo: Path) -> str:
    if sys.platform != "darwin":
        return "This sets up a macOS background service. On other systems, run `agent remind`."
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["launchctl", "unload", str(PLIST)], capture_output=True)
    PLIST.write_bytes(plistlib.dumps(plist_for(repo)))
    subprocess.run(["launchctl", "load", "-w", str(PLIST)], check=True)
    return f"Reminders now run in the background and start at login. Log: {LOG}"


def uninstall() -> str:
    if PLIST.exists():
        subprocess.run(["launchctl", "unload", "-w", str(PLIST)], capture_output=True)
        PLIST.unlink()
        return "Background reminders removed."
    return "Background reminders were not installed."
