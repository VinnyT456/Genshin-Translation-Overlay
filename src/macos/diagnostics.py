"""`run.py --check-capture`: explain why capture does or does not work.

macOS grants Screen Recording to the app that *launched* Python (Cursor, Terminal...), not
to Python or run.py. Most capture problems come down to the wrong app being allowed, so
this prints the launch chain and names the app to allow.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import Quartz

from src.macos.game_window import find_game_window, snapshot, windows_for_pid
from src.macos.genshin_app import get_genshin_pid

# Process names in the launch chain that are never the app macOS asks about.
NOT_THE_LAUNCHER = {"python", "python3", "uv", "zsh", "bash", "sh", "login"}


def ps_field(pid: int, field: str) -> str:
    """One column of `ps` output for a process, e.g. its command name or parent pid."""
    return subprocess.check_output(["ps", "-p", str(pid), "-o", f"{field}="], text=True).strip()


def launch_chain() -> list[tuple[int, str]]:
    """(pid, command) from this Python process up to launchd, child first."""
    chain = []
    pid = os.getpid()
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        try:
            chain.append((pid, ps_field(pid, "comm")))
            pid = int(ps_field(pid, "ppid"))
        except (subprocess.CalledProcessError, ValueError):
            break
    return chain


def launcher_name() -> str:
    """The app that macOS ties Screen Recording to: the first real app above the shell."""
    for pid, command in launch_chain()[1:]:  # [1:] skips this Python process itself
        name = os.path.basename(command)
        if name not in NOT_THE_LAUNCHER and "python" not in name.lower():
            return command
    return "unknown"


def print_permission_report() -> None:
    print("Screen Recording")
    print(f"  Allowed for this launcher: {bool(Quartz.CGPreflightScreenCaptureAccess())}")
    print(f"  Allow this app:            {launcher_name()!r}")
    print("    (System Settings > Privacy & Security > Screen & System Audio Recording)")
    print(f"  Python: {sys.executable}")
    print("  Launch chain (child first):")
    for pid, command in launch_chain():
        print(f"    {pid:6}  {command}")
    print("  If the switch is on but capture still fails: remove the app with -, add it")
    print("  back with +, then quit and reopen it. Or double-click 'Launch HUD.command' to")
    print("  run from Terminal instead (then allow Terminal).")


def print_window_report(pid: int) -> None:
    print("Genshin windows (the client must be at least 400×300 and not minimized)")
    for window in windows_for_pid(pid):
        marker = "  <- captured" if window.is_client else ""
        print(f"    {window.width:5}×{window.height:<5} {window.title!r}{marker}")


def probe_snapshots(window_id: int, seconds: float = 3.0) -> int:
    """Take snapshots for a few seconds; return how many succeeded."""
    succeeded = 0
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if snapshot(window_id) is not None:
            succeeded += 1
        time.sleep(1 / 15)
    return succeeded


def check_capture() -> int:
    """Print the full report. Exit code 0 when snapshots work, 1 otherwise."""
    print_permission_report()
    print()

    pid = get_genshin_pid()
    if pid is None:
        print("Genshin Impact is not running. Start the game, then run this again.")
        return 1
    print_window_report(pid)
    print()

    window = find_game_window(pid)
    if window is None:
        print("No capturable window: restore Genshin from the Dock and keep it visible.")
        return 1

    succeeded = probe_snapshots(window.id)
    if succeeded:
        print(f"Capture works: {succeeded} snapshots in 3 s.")
        return 0
    print("Capture failed: macOS returned no pixels. Check the Screen Recording app above.")
    return 1
