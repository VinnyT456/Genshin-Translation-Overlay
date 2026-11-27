"""Windows game-window discovery, Windows Graphics Capture, and overlay helpers."""

from __future__ import annotations

import ctypes
import importlib.util
import os
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PyQt6.QtCore import QRect
from PyQt6.QtGui import QGuiApplication

from src.log import log

GENSHIN_NAMES = ("genshin", "yuanshen", "原神")
MIN_WIDTH, MIN_HEIGHT = 400, 300
DWMWA_CLOAKED = 14
MONITOR_DEFAULTTONEAREST = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def contains_genshin(text: str | None) -> bool:
    return bool(text) and any(name in text.casefold() for name in GENSHIN_NAMES)


@dataclass(frozen=True)
class GameWindow:
    """Window rectangle in native screen pixels; ``id`` is the Windows HWND."""

    id: int
    x: int
    y: int
    width: int
    height: int
    title: str
    on_screen: bool

    @property
    def is_client(self) -> bool:
        # windows_for_pid() already filtered by the Genshin process. The visible title can be
        # localized or empty, so size is the reliable client-window check at this point.
        return self.width >= MIN_WIDTH and self.height >= MIN_HEIGHT

    def qt_rect(self) -> QRect:
        """Map physical Win32 coordinates to Qt's logical coordinates on this monitor."""
        hwnd = wintypes.HWND(self.id)
        monitor = _monitor_for_window(hwnd)
        if monitor is None:
            scale = _window_dpi(hwnd) / 96
            return QRect(round(self.x / scale), round(self.y / scale),
                         round(self.width / scale), round(self.height / scale))

        device, left, top, monitor_width, monitor_height = monitor
        screen = _qt_screen_for_device(device, self.id, monitor_width, monitor_height)
        if screen is None:
            scale = _window_dpi(hwnd) / 96
            return QRect(round(self.x / scale), round(self.y / scale),
                         round(self.width / scale), round(self.height / scale))

        scale = screen.devicePixelRatio()
        origin = screen.geometry().topLeft()
        return QRect(
            round(origin.x() + (self.x - left) / scale),
            round(origin.y() + (self.y - top) / scale),
            round(self.width / scale),
            round(self.height / scale),
        )


def _user32():
    global _win32_api_ready
    user32 = ctypes.windll.user32
    if not _win32_api_ready:
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        if hasattr(user32, "GetDpiForWindow"):
            user32.GetDpiForWindow.argtypes = [wintypes.HWND]
            user32.GetDpiForWindow.restype = wintypes.UINT
        _win32_api_ready = True
    return user32


def _kernel32():
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.QueryFullProcessImageNameW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _window_dpi(hwnd) -> int:
    getter = getattr(_user32(), "GetDpiForWindow", None)
    return int(getter(hwnd) or 96) if getter is not None else 96


def _dwmapi():
    dwmapi = ctypes.windll.dwmapi
    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
    ]
    dwmapi.DwmGetWindowAttribute.restype = wintypes.LONG
    return dwmapi


def _window_text(hwnd) -> str:
    user32 = _user32()
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value.strip()


@lru_cache(maxsize=256)
def _process_path(pid: int) -> str:
    kernel32 = _kernel32()
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value
    finally:
        kernel32.CloseHandle(process)


def _window_records() -> list[tuple[int, int, str, str, tuple[int, int, int, int], bool]]:
    """Return (hwnd, pid, title, exe path, rect, visible) for normal top-level windows."""
    user32 = _user32()
    records = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            return True
        title = _window_text(hwnd)
        cloaked = wintypes.DWORD()
        try:
            _dwmapi().DwmGetWindowAttribute(
                hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
            )
        except (AttributeError, OSError):
            pass
        process_path = _process_path(int(pid.value))
        records.append((
            int(hwnd), int(pid.value), title, process_path,
            (rect.left, rect.top, width, height),
            not bool(user32.IsIconic(hwnd)) and not bool(cloaked.value),
        ))
        return True

    callback = callback_type(visit)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.EnumWindows(callback, 0)
    return records


def windows_for_pid(pid: int) -> list[GameWindow]:
    windows = []
    for hwnd, owner_pid, title, _path, rect, visible in _window_records():
        if owner_pid != pid:
            continue
        # The PID was selected from its executable identity (or, if unavailable, title), so
        # don't reject the client when Windows localizes or changes the visible title.
        x, y, width, height = rect
        windows.append(GameWindow(hwnd, x, y, width, height, title, visible))
    return windows


def get_genshin_pid() -> int | None:
    records = _window_records()
    candidates = []
    for _hwnd, pid, title, path, rect, visible in records:
        executable_match = contains_genshin(os.path.basename(path))
        # A browser can have "Genshin Impact" in its tab title. Only use a window title
        # when Windows would not let us inspect its process path.
        title_match = not path and contains_genshin(title)
        if executable_match or title_match:
            candidates.append((pid, executable_match, visible, rect[2] * rect[3]))
    if not candidates:
        return None
    foreground = _foreground_pid()
    active = [candidate for candidate in candidates if candidate[0] == foreground]
    pool = active or candidates
    return max(pool, key=lambda candidate: (candidate[1], candidate[2], candidate[3]))[0]


def find_game_window(pid: int) -> GameWindow | None:
    clients = [window for window in windows_for_pid(pid) if window.is_client]
    if not clients:
        return None
    foreground = int(_user32().GetForegroundWindow() or 0)
    return max(clients, key=lambda window: (window.id == foreground, window.on_screen,
                                             window.width * window.height))


def _foreground_pid() -> int:
    hwnd = _user32().GetForegroundWindow()
    pid = wintypes.DWORD()
    if hwnd:
        _user32().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def focus_genshin(pid: int) -> bool:
    window = find_game_window(pid)
    if window is None:
        return False
    user32 = _user32()
    if user32.IsIconic(wintypes.HWND(window.id)):
        user32.ShowWindow(wintypes.HWND(window.id), 9)  # SW_RESTORE
    return bool(user32.SetForegroundWindow(wintypes.HWND(window.id)))


def genshin_is_focused(pid: int) -> bool:
    return _foreground_pid() == pid


def _monitor_for_window(hwnd) -> tuple[str, int, int, int, int] | None:
    """Monitor device name and physical origin for a window's DPI conversion."""
    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    user32 = _user32()
    handle = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not handle:
        return None
    info = MONITORINFOEXW()
    info.cbSize = ctypes.sizeof(info)
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    if not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
        return None
    return (
        info.szDevice,
        int(info.rcMonitor.left),
        int(info.rcMonitor.top),
        int(info.rcMonitor.right - info.rcMonitor.left),
        int(info.rcMonitor.bottom - info.rcMonitor.top),
    )


def _qt_screen_for_device(device: str, hwnd, physical_width: int, physical_height: int):
    app = QGuiApplication.instance()
    screens = [] if app is None else app.screens()
    normalized = device.casefold().replace("\\\\?\\", "").replace("\\\\.\\", "")
    for screen in screens:
        name = screen.name().casefold().replace("\\\\?\\", "").replace("\\\\.\\", "")
        if name == normalized:
            return screen
    # Qt versions/drivers sometimes expose a different screen name. Prefer the screen whose
    # physical-size estimate most closely matches this Win32 monitor's size and device scale.
    if not screens:
        return None
    scale = _window_dpi(hwnd) / 96
    return min(
        screens,
        key=lambda screen: (
            abs(screen.devicePixelRatio() - scale)
            + abs(screen.geometry().width() * screen.devicePixelRatio() - physical_width) / max(1, physical_width)
            + abs(screen.geometry().height() * screen.devicePixelRatio() - physical_height) / max(1, physical_height)
        ),
    )


# Windows Graphics Capture uses a native frame callback. Keep only the newest frame so the
# existing Qt timer can continue pulling at its configured rate without blocking the UI.
_capture_lock = threading.RLock()
_capture_object = None
_capture_control = None
_capture_hwnd: int | None = None
_capture_frame: np.ndarray | None = None
_capture_closed = False
_capture_generation = 0
_capture_retry_at = 0.0
_win32_api_ready = False


def capture_backend_available() -> bool:
    if importlib.util.find_spec("windows_capture") is None:
        return False
    try:
        import windows_capture  # noqa: F401
    except Exception:
        return False
    return True


def has_capture_permission() -> bool:
    # Capturing a specific HWND through Windows Graphics Capture does not use macOS-style
    # Screen Recording permission prompts.
    return True


def ask_for_capture_permission() -> None:
    pass


def _stop_session_locked():
    global _capture_object, _capture_control, _capture_hwnd, _capture_frame, _capture_closed
    control = _capture_control
    _capture_object = _capture_control = _capture_hwnd = _capture_frame = None
    _capture_closed = False
    return control


def _stop_control(control) -> None:
    # stop() joins the capture thread. Call it outside _capture_lock so its frame callback
    # can finish if it was waiting to publish one last frame.
    if control is None:
        return
    try:
        control.stop()
    except Exception:
        pass


def stop_capture() -> None:
    global _capture_generation
    with _capture_lock:
        _capture_generation += 1
        control = _stop_session_locked()
    _stop_control(control)


def _start_capture(hwnd: int) -> None:
    global _capture_object, _capture_control, _capture_hwnd, _capture_frame
    global _capture_closed, _capture_generation, _capture_retry_at
    if not capture_backend_available():
        return
    try:
        from windows_capture import WindowsCapture
    except Exception as error:
        log("capture", f"Windows Graphics Capture is unavailable: {error}")
        return

    with _capture_lock:
        if _capture_hwnd == hwnd and not _capture_closed:
            return
        if time.monotonic() < _capture_retry_at and _capture_hwnd == hwnd:
            return
        old_control = _stop_session_locked()
        _capture_generation += 1
        generation = _capture_generation
        _capture_hwnd = hwnd
        _capture_frame = None
        _capture_closed = False
    _stop_control(old_control)

    try:
        capture = WindowsCapture(
            cursor_capture=False,
            draw_border=False,
            minimum_update_interval=50,
            window_hwnd=hwnd,
        )

        @capture.event
        def on_frame_arrived(frame, _capture_control):
            global _capture_frame
            pixels = frame.convert_to_bgr().frame_buffer.copy()
            with _capture_lock:
                if generation == _capture_generation:
                    _capture_frame = pixels

        @capture.event
        def on_closed():
            global _capture_closed, _capture_frame, _capture_retry_at
            with _capture_lock:
                if generation == _capture_generation:
                    _capture_closed = True
                    _capture_frame = None
                    _capture_retry_at = time.monotonic() + 2.0

        control = capture.start_free_threaded()
    except Exception as error:
        with _capture_lock:
            if generation == _capture_generation:
                _capture_closed = True
                _capture_retry_at = time.monotonic() + 2.0
        log("capture", f"Windows Graphics Capture could not start: {error}")
        return

    with _capture_lock:
        if generation == _capture_generation:
            _capture_object = capture
            _capture_control = control


def _window_bounds(hwnd: int) -> tuple[int, int, int, int] | None:
    rect = wintypes.RECT()
    if not _user32().GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def snapshot(window_id: int, region: tuple[float, float, float, float] | None = None) -> np.ndarray | None:
    """Return a recent BGR frame from a Genshin HWND, optionally cropped to a screen region."""
    hwnd = int(window_id)
    with _capture_lock:
        need_start = _capture_hwnd != hwnd or _capture_closed
    if need_start:
        _start_capture(hwnd)
    with _capture_lock:
        frame = _capture_frame
        if frame is None:
            return None
        image = frame.copy()

    if region is None:
        return image
    bounds = _window_bounds(hwnd)
    if bounds is None:
        return None
    left, top, width, height = bounds
    if width <= 0 or height <= 0:
        return None
    x, y, region_width, region_height = region
    # WGC may omit a resize border, so crop by normalized position instead of raw pixels.
    x0 = max(0, min(image.shape[1], round((x - left) / width * image.shape[1])))
    y0 = max(0, min(image.shape[0], round((y - top) / height * image.shape[0])))
    x1 = max(x0, min(image.shape[1], round((x + region_width - left) / width * image.shape[1])))
    y1 = max(y0, min(image.shape[0], round((y + region_height - top) / height * image.shape[0])))
    cropped = image[y0:y1, x0:x1]
    return None if cropped.size == 0 else cropped.copy()


def configure_overlay(_widget) -> None:
    # Qt's WindowStaysOnTopHint / Tool flags in OverlayWindow cover the Windows behavior.
    pass


def invalidate_shadow(_widget) -> None:
    pass


def order_front(widget) -> None:
    widget.raise_()


def set_ignores_mouse(_widget, _ignore: bool) -> bool:
    # Tell OverlayWindow to use Qt's WindowTransparentForInput flag on Windows.
    return False

