"""Shared HUD placement, with game-window coordinates mapped into Qt screen coordinates."""

from __future__ import annotations

from PyQt6.QtCore import QRect

from src.platforms import GameWindow, find_game_window

# HUD size as a fraction of the game window, kept within (smallest, largest) in points.
WIDTH_FRACTION, WIDTH_LIMITS = 0.45, (440, 580)
HEIGHT_FRACTION, HEIGHT_LIMITS = 0.6, (300, 560)
TOP_FRACTION, TOP_MINIMUM = 0.11, 88
RIGHT_FRACTION, RIGHT_MINIMUM = 0.09, 112


def clamp(value: int, limits: tuple[int, int]) -> int:
    smallest, largest = limits
    return max(smallest, min(value, largest))


def qt_rect_for_window(window: GameWindow) -> QRect:
    """Return the game rectangle in Qt's global logical-pixel coordinate system."""
    mapper = getattr(window, "qt_rect", None)
    if callable(mapper):
        return mapper()
    return QRect(window.x, window.y, window.width, window.height)


def hud_rect_for_game(game: QRect, scale: float = 1.0) -> QRect:
    game_width, game_height = game.width(), game.height()
    width = int(clamp(int(game_width * WIDTH_FRACTION), WIDTH_LIMITS) * scale)
    height = int(clamp(int(game_height * HEIGHT_FRACTION), HEIGHT_LIMITS) * scale)
    top = max(TOP_MINIMUM, int(game_height * TOP_FRACTION))
    right = max(RIGHT_MINIMUM, int(game_width * RIGHT_FRACTION))
    return QRect(game.x() + game_width - width - right, game.y() + top, width, height)


def game_rect_for_pid(pid: int) -> QRect | None:
    window = find_game_window(pid)
    return None if window is None else qt_rect_for_window(window)

