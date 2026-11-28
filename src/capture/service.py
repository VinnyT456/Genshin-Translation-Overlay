"""Capture the Genshin window and feed its frames to the dialogue worker.

Runs on the Qt main thread with three timers:
    find timer   (1 s)    - is Genshin running, which window, do we have permission?
    grab timer   (~30 fps) - snapshot the dialogue strip of the game window for the worker
    status timer (5 s)    - print a one-line status, useful when nothing seems to happen

Capture uses the native window-capture backend for the current platform. macOS requires Screen
Recording permission; Windows targets the Genshin window with Windows Graphics Capture.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from enum import StrEnum

import numpy as np
from PyQt6.QtCore import QObject, QTimer

from src.capture import ocr, text_detector
from src.capture.bridge import CaptureBridge
from src.capture.dialogue import cut_strip, strip_region
from src.capture.languages import normalise
from src.capture.worker import DialogueWorker
from src.log import log
from src.platforms import (
    GameWindow,
    ask_for_capture_permission,
    capture_backend_available,
    find_game_window,
    get_genshin_pid,
    has_capture_permission,
    snapshot,
    stop_capture,
)

FIND_INTERVAL_MS = 1000
# ~20 fps is enough to notice the typewriter finishing; 60 fps burned the main thread on
# snapshots while the OCR worker was idle most of the time.
GRAB_INTERVAL_MS = 50
STATUS_INTERVAL_MS = 5000
# No successful snapshot for this long while the window exists means capture is stuck.
STALL_SECONDS = 4.0
class CaptureState(StrEnum):
    NO_PERMISSION = "no_permission"  # Screen Recording not allowed for the launcher
    NO_GAME = "no_game"  # Genshin is not running
    NO_WINDOW = "no_window"  # Genshin runs but has no capturable window (minimized?)
    STARTING = "starting"  # window found, waiting for the first snapshot
    LIVE = "live"  # snapshots are arriving
    STALLED = "stalled"  # snapshots stopped arriving
    NO_BACKEND = "no_backend"  # native capture backend is unavailable on this OS


def has_screen_recording() -> bool:
    """Compatibility name retained for callers; delegates to the current platform."""
    return has_capture_permission()


class CaptureService(QObject):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.bridge = CaptureBridge(self)
        self.worker = DialogueWorker(self.bridge)

        self.state: CaptureState | None = None
        self.pid: int | None = None
        self.window_id: int | None = None
        self.window: GameWindow | None = None  # the game window as of the last find_game
        self.region_works = True  # False once partial snapshots proved unreliable
        self.last_snapshot_at = 0.0  # time.monotonic() of the newest good snapshot
        self.started_at = 0.0  # when the current window was found
        self.snapshots = 0
        self.failed_snapshots = 0
        self.asked_for_permission = False
        self.started = False  # becomes True in `start`
        self.ocr_ready = False  # True once the recognizer and text detector are loaded
        self.ocr_load_id = 0  # bumps on each load so a stale thread cannot mark ready

        self.find_timer = self.make_timer(FIND_INTERVAL_MS, self.find_game)
        self.grab_timer = self.make_timer(GRAB_INTERVAL_MS, self.grab_frame)
        self.status_timer = self.make_timer(STATUS_INTERVAL_MS, self.print_status)

    def make_timer(self, interval_ms: int, callback) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(interval_ms)
        timer.timeout.connect(callback)
        return timer

    # ----- lifecycle -----

    def start(self) -> None:
        self.started = True
        self.worker.start()
        self.load_ocr_in_background()
        self.find_game()
        self.find_timer.start()
        self.status_timer.start()

    def stop(self) -> None:
        for timer in (self.find_timer, self.grab_timer, self.status_timer):
            timer.stop()
        self.worker.stop()
        stop_capture()

    def set_min_score(self, min_score: float) -> None:
        """OCR confidence threshold (0..1), from Settings > Capture."""
        self.worker.min_score = min_score

    def set_language(self, language: str) -> None:
        """Read the game's dialogue in `language` (a code from `capture.languages`).

        The model for a language is built the first time it is needed, which can take a
        while (and downloads it once), so it is loaded in the background right away.
        """
        language = normalise(language)
        if language == self.worker.language:
            return
        self.worker.set_language(language)
        if self.started:
            self.load_ocr_in_background()

    def load_ocr_in_background(self) -> None:
        """Loading OCR models takes several seconds; do it off the main thread."""
        language = self.worker.language
        self.ocr_load_id += 1
        load_id = self.ocr_load_id
        self.set_ocr_ready(False)

        def load() -> None:
            log("capture", f"Loading OCR models for {language} in parallel (the first run may take a while)...")
            self.set_ocr_progress(0, load_id)
            try:
                with ThreadPoolExecutor(max_workers=2, thread_name_prefix="ocr-model") as pool:
                    futures = (
                        pool.submit(ocr.load, language),
                        pool.submit(text_detector.load),
                    )
                    completed = 0
                    for future in as_completed(futures):
                        future.result()
                        completed += 1
                        self.set_ocr_progress(50 if completed == 1 else 100, load_id)
            except Exception as error:
                log("capture", f"OCR or text detector failed to load: {error}")
                if load_id == self.ocr_load_id:
                    self.set_ocr_progress(-1, load_id)
                return
            if load_id != self.ocr_load_id:
                return  # a newer language load started meanwhile
            log("capture", "OCR and text detector ready.")
            self.set_ocr_ready(True)

        threading.Thread(target=load, name="ocr-load", daemon=True).start()

    def set_ocr_ready(self, ready: bool) -> None:
        """Tell the HUD whether text recognition can run yet."""
        if ready == self.ocr_ready:
            return
        self.ocr_ready = ready
        self.bridge.ocr_ready.emit(ready)

    def set_ocr_progress(self, progress: int, load_id: int | None = None) -> None:
        """Send OCR model-load progress to the HUD (called from the loader thread)."""
        if progress != -1 and progress != 0 and progress != 50 and progress != 100:
            raise ValueError(f"Unexpected OCR load progress: {progress}")
        if load_id is not None and load_id != self.ocr_load_id:
            return
        self.bridge.ocr_progress.emit(progress)

    # ----- finding the game (every second) -----

    def find_game(self) -> None:
        if not capture_backend_available():
            self.stop_grabbing(CaptureState.NO_BACKEND)
            return
        if not has_screen_recording():
            self.stop_grabbing(CaptureState.NO_PERMISSION)
            self.ask_for_permission_once()
            return

        self.pid = get_genshin_pid()
        if self.pid is None:
            self.stop_grabbing(CaptureState.NO_GAME)
            return

        window = find_game_window(self.pid)
        if window is None or not window.on_screen:
            self.stop_grabbing(CaptureState.NO_WINDOW)
            return

        # Keep the latest position and size: the partial snapshots are cut from them.
        self.window = window
        if window.id != self.window_id:
            # A new window (first start, or the game restarted / changed display mode).
            self.window_id = window.id
            self.started_at = time.monotonic()
            log("capture", f"Capturing the Genshin window ({window.width}×{window.height}).")
        if not self.grab_timer.isActive():
            self.grab_timer.start()

        self.update_state()

    def update_state(self) -> None:
        """Decide between starting / live / stalled from how recent the last snapshot is."""
        now = time.monotonic()
        if self.last_snapshot_at >= self.started_at:
            stalled = now - self.last_snapshot_at > STALL_SECONDS
            self.set_state(CaptureState.STALLED if stalled else CaptureState.LIVE)
        elif now - self.started_at > STALL_SECONDS:
            self.set_state(CaptureState.STALLED)
        else:
            self.set_state(CaptureState.STARTING)

    def stop_grabbing(self, state: CaptureState) -> None:
        self.grab_timer.stop()
        self.window_id = None
        self.window = None
        stop_capture()
        self.set_state(state)

    def ask_for_permission_once(self) -> None:
        """Request capture access if this platform has a one-time permission prompt."""
        if self.asked_for_permission:
            return
        self.asked_for_permission = True
        ask_for_capture_permission()

    def set_state(self, state: CaptureState) -> None:
        if state != self.state:
            self.state = state
            self.bridge.capture_state.emit(state.value)

    # ----- grabbing frames (~30 times a second) -----

    def grab_frame(self) -> None:
        if self.window is None:
            return
        strip = self.grab_strip(self.window)
        if strip is None:
            self.failed_snapshots += 1
            return
        self.snapshots += 1
        self.last_snapshot_at = time.monotonic()
        if self.state != CaptureState.LIVE:
            self.update_state()  # show "live" right away instead of on the next find tick
        self.worker.submit(strip)

    def grab_strip(self, window: GameWindow) -> np.ndarray | None:
        """The dialogue strip of the game window, as a BGR image, or None if capture failed.

        Asks the platform backend for only that strip when supported. If that ever fails or
        returns something of the wrong shape, falls back to capturing the whole window and
        cutting the strip out ourselves.
        """
        if self.region_works:
            region = strip_region(window.x, window.y, window.width, window.height)
            strip = snapshot(window.id, region)
            if strip is not None:
                expected_ratio = region[2] / region[3]
                actual_ratio = strip.shape[1] / strip.shape[0]
                if abs(actual_ratio - expected_ratio) / expected_ratio < 0.05:
                    return strip
                log("capture", "Partial snapshots returned an unexpected size; capturing the whole window instead.")
                self.region_works = False

        frame = snapshot(window.id)
        return None if frame is None else cut_strip(frame)

    # ----- status line (every 5 seconds) -----

    def print_status(self) -> None:
        if self.window_id is None:
            return
        stats = self.worker.stats
        message = (
            f"state={self.state} snapshots={self.snapshots} failed={self.failed_snapshots} "
            f"| frames={stats.frames} ocr={stats.ocr_runs} skipped={stats.ocr_skipped}"
        )
        if stats.last_read:
            message += f" | last raw OCR: {stats.last_read}"
        shown = self.worker.shown_key()
        if shown:
            message += f" | accepted: {shown[0]} | {shown[1]}"
        log("capture", message)
