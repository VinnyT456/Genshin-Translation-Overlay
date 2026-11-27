"""Fade the HUD in and out, and decide when it lets clicks through to the game.

    Genshin not in front      fully transparent and click-through
    cursor over the HUD       fades out (or dims to a chosen level) so the game shows through,
                              if "hide on hover" is on, except over the control strip
    cursor over a button      takes the click; everywhere else the HUD is click-through,
                              so clicks land on the game underneath
    ⌥ held                    the whole HUD takes clicks (to drag it, or click a word)

Animating `windowOpacity` instead of hiding the window avoids flicker and focus changes.
"""

from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QObject, QPropertyAnimation, Qt, QTimer
from PyQt6.QtGui import QCursor, QGuiApplication

from src.platforms import order_front

# How often the cursor position and the ⌥ key are checked.
POLL_INTERVAL_MS = 40

# Fade durations: hiding with the game is quick, coming back is a little gentler.
FADE_OUT_WITH_GAME_MS = 160
FADE_OUT_ON_HOVER_MS = 140
FADE_IN_MS = 220


class HoverFade(QObject):
    def __init__(self, window, is_busy=lambda: False, hidden_opacity=lambda: 0.0, parent=None):
        """`window` is the OverlayWindow. `is_busy()` is True while the user interacts with it
        (popup open, dragging). `hidden_opacity()` is the dim level while hovered, 0..1."""
        super().__init__(parent or window)
        self.hud_window = window
        self.is_busy = is_busy
        self.hidden_opacity = hidden_opacity

        self.enabled = True  # Settings > Overlay > Hide on hover
        self.game_visible = True  # the game is in front (see GameDock)
        self.faded_out = False  # cursor is over the HUD, so it has faded
        self.taking_clicks = False  # ⌥ held or cursor on a button
        self.target_opacity: float | None = None  # where the running animation is heading

        self.animation = QPropertyAnimation(window, b"windowOpacity", self)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_INTERVAL_MS)
        self.timer.timeout.connect(self.poll)

    def start(self) -> None:
        self.timer.start()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            self.faded_out = False
        self.apply()

    def set_game_visible(self, visible: bool) -> None:
        if visible != self.game_visible:
            self.game_visible = visible
            self.apply()

    def refresh(self) -> None:
        """Re-evaluate after settings changed (dim level, click-through)."""
        self.target_opacity = None  # force apply() to restart the animation
        self.apply()

    def poll(self) -> None:
        """Runs every POLL_INTERVAL_MS: has the cursor or the ⌥ key changed anything?"""
        if not self.game_visible:
            return
        cursor = QCursor.pos()
        over_hud = self.hud_window.geometry().contains(cursor)
        option_held = bool(
            QGuiApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.AltModifier
        )
        # Two separate questions: should the HUD stay visible (control strip, scrollbar), and
        # should it take the click (only real buttons). Between buttons the strip is visible
        # but click-through, so the game underneath stays usable.
        keep_visible = option_held or self.hud_window.is_handle_at(cursor)
        taking_clicks = option_held or self.hud_window.is_button_at(cursor)
        faded_out = self.enabled and over_hud and not keep_visible and not self.is_busy()
        if faded_out != self.faded_out or taking_clicks != self.taking_clicks:
            self.faded_out = faded_out
            self.taking_clicks = taking_clicks
            self.apply()

    def apply(self) -> None:
        """Work out the target opacity and click-through, then animate towards them."""
        if not self.game_visible:
            target, ignore_mouse, duration = 0.0, True, FADE_OUT_WITH_GAME_MS
        elif self.faded_out:
            target, ignore_mouse, duration = self.hidden_opacity(), True, FADE_OUT_ON_HOVER_MS
        else:
            target, duration = 1.0, FADE_IN_MS
            wants_clicks = self.taking_clicks or self.is_busy()
            ignore_mouse = self.hud_window.click_through_setting() and not wants_clicks
        self.hud_window.set_ignores_mouse(ignore_mouse)

        if target == self.target_opacity:
            return  # already heading there
        if target > 0 and self.target_opacity in (None, 0.0):
            # Coming back from invisible: raise the window above the game first.
            order_front(self.hud_window)
        self.target_opacity = target
        self.animation.stop()
        self.animation.setDuration(duration)
        self.animation.setStartValue(self.hud_window.windowOpacity())
        self.animation.setEndValue(target)
        self.animation.start()
