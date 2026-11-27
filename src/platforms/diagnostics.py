"""Platform-aware ``--check-capture`` entry point."""

from __future__ import annotations

import sys


def check_capture() -> int:
    if sys.platform == "darwin":
        from src.macos.diagnostics import check_capture as mac_check_capture

        return mac_check_capture()
    if sys.platform == "win32":
        from src.platforms import (
            capture_backend_available,
            find_game_window,
            get_genshin_pid,
            snapshot,
        )
        from src.platforms.windows import windows_for_pid

        if not capture_backend_available():
            print("Windows Graphics Capture is unavailable. Reinstall with `uv sync` on Windows.")
            return 1
        pid = get_genshin_pid()
        if pid is None:
            print("Genshin Impact is not running. Start the game, then run this again.")
            return 1
        print("Genshin windows (the client must be at least 400×300):")
        for window in windows_for_pid(pid):
            marker = "  <- captured" if window.is_client else ""
            print(f"  {window.width:5}×{window.height:<5} {window.title!r}{marker}")
        window = find_game_window(pid)
        if window is None:
            print("No capturable Genshin window. Restore the game and keep it visible.")
            return 1

        print("Starting a Windows Graphics Capture window session…")
        import time

        deadline = time.monotonic() + 5.0
        image = None
        while time.monotonic() < deadline:
            image = snapshot(window.id)
            if image is not None:
                break
            time.sleep(0.05)
        if image is None:
            print("No frames received. Keep Genshin visible and check Windows Graphics Capture support.")
            return 1
        print(f"Capture works: received a {image.shape[1]}×{image.shape[0]} frame.")
        return 0
    print("Live game capture is currently supported on macOS and Windows.")
    return 1

