"""Keep the HUD attached to the Genshin window: follow it around, and show the HUD only while
the game (or the HUD itself) is in front.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

from src.platforms import find_game_window, genshin_is_focused, get_genshin_pid
from src.platforms.geometry import hud_rect_for_game, qt_rect_for_window

# Following the window is checked often (smooth when the game is dragged); looking up the
# game process is slower, so it only happens every PID_RECHECK_TICKS ticks (about once a second).
SYNC_INTERVAL_MS = 50
PID_RECHECK_TICKS = 20

# Genshin reports two nearly identical window frames (±3 px) on alternating scans. Moves
# smaller than this are ignored, otherwise the HUD would jitter.
JITTER_PX = 4


def nearly_equal(a: QRect, b: QRect) -> bool:
    pairs = (
        (a.x(), b.x()),
        (a.y(), b.y()),
        (a.width(), b.width()),
        (a.height(), b.height()),
    )
    return all(abs(first - second) <= JITTER_PX for first, second in pairs)


class GameDock(QObject):
    game_found = pyqtSignal(bool)  # Genshin started (True) or quit (False)

    def __init__(self, overlay, settings_store, parent=None):
        super().__init__(parent)
        self.overlay = overlay  # the OverlayWindow to move
        self.store = settings_store
        self.pid: int | None = None  # Genshin's process id, None while it is not running
        self.ticks = 0
        self.last_rect: QRect | None = None  # where the HUD was docked last time

        self.timer = QTimer(self)
        self.timer.setInterval(SYNC_INTERVAL_MS)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.sync)
        # Any settings change (HUD size, offsets) may move the slot: re-dock on the next tick.
        settings_store.subscribe(lambda settings: self.force_redock())

    def start(self) -> None:
        self.sync()
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()

    def force_redock(self) -> None:
        self.last_rect = None

    def sync(self) -> None:
        """One tick: find the game, update visibility, and move the HUD if the game moved."""
        if self.pid is None or self.ticks % PID_RECHECK_TICKS == 0:
            pid = get_genshin_pid()
            if pid != self.pid:
                self.pid = pid
                self.last_rect = None
                self.game_found.emit(pid is not None)
        self.ticks += 1
        if self.pid is None:
            self.overlay.set_game_visible(False)  # the game quit: nothing to attach to
            return

        settings = self.store.current

        # No game window, or one that is not on screen (minimized, or on another Space):
        # hide the HUD. Checked first because a minimized game is often still the frontmost
        # app, so the focus test below would wrongly say "focused".
        window = find_game_window(self.pid)
        if window is None or not window.on_screen:
            self.overlay.set_game_visible(False)
            return

        if settings.show_only_when_focused:
            # Our own app counts as "in front" too, e.g. while clicking the HUD.
            ours = QApplication.applicationState() == Qt.ApplicationState.ApplicationActive
            self.overlay.set_game_visible(ours or genshin_is_focused(self.pid))
        else:
            self.overlay.set_game_visible(True)

        game = qt_rect_for_window(window)
        rect = hud_rect_for_game(game, settings.hud_scale / 100)
        if self.last_rect is not None and nearly_equal(rect, self.last_rect):
            return
        self.last_rect = rect
        self.overlay.apply_dock(rect)
