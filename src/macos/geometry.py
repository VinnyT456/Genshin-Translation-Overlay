"""Where the HUD docks: the empty area under Genshin's top-right menu row.

All rectangles are QRects in global screen points (top-left origin), the space Qt uses.
"""

from __future__ import annotations

from PyQt6.QtCore import QRect

from src.macos.game_window import find_game_window

# HUD size as a fraction of the game window, kept within (smallest, largest) in points.
# The height is only a ceiling: the HUD shrinks to fit the text and grows up to this height
# for long lines, scrolling only beyond it.
WIDTH_FRACTION, WIDTH_LIMITS = 0.45, (440, 580)
HEIGHT_FRACTION, HEIGHT_LIMITS = 0.6, (300, 560)

# Distance from the game's top-right corner: below the menu icons, left of the ping display.
# Each is a fraction of the game size, but never less than the minimum in points.
TOP_FRACTION, TOP_MINIMUM = 0.11, 88
RIGHT_FRACTION, RIGHT_MINIMUM = 0.09, 112


def clamp(value: int, limits: tuple[int, int]) -> int:
    smallest, largest = limits
    return max(smallest, min(value, largest))


def hud_rect_for_game(game: QRect, scale: float = 1.0) -> QRect:
    """The HUD slot for a game window. `scale` (Settings > HUD size) grows it from its
    top-right corner, so it expands leftwards and downwards, away from the screen edge.
    """
    game_width, game_height = game.width(), game.height()
    width = int(clamp(int(game_width * WIDTH_FRACTION), WIDTH_LIMITS) * scale)
    height = int(clamp(int(game_height * HEIGHT_FRACTION), HEIGHT_LIMITS) * scale)
    top = max(TOP_MINIMUM, int(game_height * TOP_FRACTION))
    right = max(RIGHT_MINIMUM, int(game_width * RIGHT_FRACTION))
    x = game.x() + game_width - width - right
    y = game.y() + top
    return QRect(x, y, width, height)


def game_rect_for_pid(pid: int) -> QRect | None:
    """The game window's rectangle, or None if Genshin has no client window right now."""
    window = find_game_window(pid)
    if window is None:
        return None
    return QRect(window.x, window.y, window.width, window.height)
