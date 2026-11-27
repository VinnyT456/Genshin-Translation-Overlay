"""Platform-specific game capture and native overlay helpers.

The rest of the app imports this module instead of importing AppKit/Quartz directly. Keeping
the choice here lets OCR, translation, and the Qt interface stay shared across macOS/Windows.
"""

from __future__ import annotations

import sys

if sys.platform == "darwin":
    from src.macos.game_window import GameWindow, find_game_window, snapshot
    from src.macos.genshin_app import focus_genshin, genshin_is_focused, get_genshin_pid
    from src.macos.window import (
        configure_overlay,
        invalidate_shadow,
        order_front,
        set_ignores_mouse,
    )

    def capture_backend_available() -> bool:
        return True

    def has_capture_permission() -> bool:
        import Quartz

        return bool(Quartz.CGPreflightScreenCaptureAccess())

    def ask_for_capture_permission() -> None:
        import Quartz
        from AppKit import NSWorkspace
        from Foundation import NSURL

        Quartz.CGRequestScreenCaptureAccess()
        settings_url = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(settings_url))

    def stop_capture() -> None:
        pass

elif sys.platform == "win32":
    from src.platforms.windows import (
        GameWindow,
        ask_for_capture_permission,
        capture_backend_available,
        configure_overlay,
        find_game_window,
        focus_genshin,
        genshin_is_focused,
        get_genshin_pid,
        has_capture_permission,
        invalidate_shadow,
        order_front,
        set_ignores_mouse,
        snapshot,
        stop_capture,
    )

else:  # importing the app on another OS still permits --demo to work.
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class GameWindow:
        id: int
        x: int
        y: int
        width: int
        height: int
        title: str
        on_screen: bool

        @property
        def is_client(self) -> bool:
            return False

    def _unsupported(*_args, **_kwargs):
        return None

    find_game_window = snapshot = focus_genshin = genshin_is_focused = get_genshin_pid = _unsupported
    ask_for_capture_permission = stop_capture = configure_overlay = invalidate_shadow = _unsupported

    def capture_backend_available() -> bool:
        return False

    def has_capture_permission() -> bool:
        return False

    def order_front(widget) -> None:
        widget.raise_()

    def set_ignores_mouse(_widget, _ignore: bool) -> bool:
        return False

