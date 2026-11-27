"""Find the Genshin client window and take snapshots of it, using macOS's Quartz window APIs.

Both the capture service (to grab frames) and the HUD dock (to follow the game's position)
use `find_game_window`, so they always agree on which window is "the game".
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
import Quartz

from src.macos.genshin_app import contains_genshin

# Besides the game itself, Genshin owns menu-bar strips (1512×33) and a small icon window
# (64×64). Anything smaller than this is not the game client.
MIN_WIDTH, MIN_HEIGHT = 400, 300


@dataclass(frozen=True)
class GameWindow:
    """One window, in global screen points with the origin at the top-left of the main
    display. That is the same coordinate space Qt uses on macOS, so no conversion is needed.
    """

    id: int  # Quartz window number, needed to take a snapshot
    x: int
    y: int
    width: int
    height: int
    title: str
    on_screen: bool  # False when minimized or on another Space

    @property
    def is_client(self) -> bool:
        """True for the actual game window (as opposed to menu strips and icons)."""
        # The client is titled "Genshin Impact"; an untitled window is accepted as well,
        # because some display modes report no title at all.
        title_ok = not self.title or contains_genshin(self.title)
        big_enough = self.width >= MIN_WIDTH and self.height >= MIN_HEIGHT
        return title_ok and big_enough


def windows_for_pid(pid: int) -> list[GameWindow]:
    """Every normal (layer 0) window owned by the process `pid`, including off-screen ones."""
    window_list = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionAll, Quartz.kCGNullWindowID
    )
    windows = []
    for info in window_list or []:
        owner = int(info.get("kCGWindowOwnerPID", 0))
        layer = int(info.get("kCGWindowLayer", 0))  # 0 = normal app windows
        if owner != pid or layer != 0:
            continue
        bounds = info["kCGWindowBounds"]
        windows.append(
            GameWindow(
                id=int(info["kCGWindowNumber"]),
                x=int(bounds["X"]),
                y=int(bounds["Y"]),
                width=int(bounds["Width"]),
                height=int(bounds["Height"]),
                title=(info.get("kCGWindowName") or "").strip(),
                on_screen=bool(info.get("kCGWindowIsOnscreen", False)),
            )
        )
    return windows


def find_game_window(pid: int) -> GameWindow | None:
    """The game client window, or None when there is none (game minimized, still loading).

    If several windows qualify, prefer one that is on screen, then the largest.
    """
    clients = [window for window in windows_for_pid(pid) if window.is_client]
    if not clients:
        return None
    return max(clients, key=lambda window: (window.on_screen, window.width * window.height))


def snapshot(window_id: int, region: tuple[float, float, float, float] | None = None) -> np.ndarray | None:
    """The pixels of one window as a BGR image (OpenCV's format), or None if macOS refused.

    `region` is (x, y, width, height) in global screen points, the same space as
    `GameWindow`. When given, only that part of the window is captured, which is much less
    data to copy than the whole window. Without it the whole window is captured.

    Needs Screen Recording permission for the app that launched Python (Cursor, Terminal).
    """
    # CGRectNull means "just the window's own bounds".
    bounds = Quartz.CGRectMake(*region) if region else Quartz.CGRectNull
    image = Quartz.CGWindowListCreateImage(
        bounds,
        Quartz.kCGWindowListOptionIncludingWindow,
        window_id,
        Quartz.kCGWindowImageBoundsIgnoreFraming,  # no window shadow around the edges
    )
    if image is None:
        return None

    width = Quartz.CGImageGetWidth(image)
    height = Quartz.CGImageGetHeight(image)
    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(image))
    if width < 1 or height < 1 or data is None:
        return None

    # Each row of pixels may be padded at the end (common on Retina displays), so the real
    # row length in bytes is not always width * 4. Reshape by the padded length, then trim.
    bytes_per_row = Quartz.CGImageGetBytesPerRow(image)
    pixels = np.frombuffer(bytes(data), dtype=np.uint8)
    if pixels.size < height * bytes_per_row:
        return None
    rows = pixels[: height * bytes_per_row].reshape(height, bytes_per_row // 4, 4)
    bgra = rows[:, :width]
    return cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)
