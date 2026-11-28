"""Qt signals that carry capture results from the worker thread to the UI."""

from PyQt6.QtCore import QObject, pyqtSignal


class CaptureBridge(QObject):
    """Emitting these from any thread is safe: Qt queues them onto the main thread."""

    dialogue_visible = pyqtSignal(bool)  # a speaker and a line are both on screen (or not)
    dialogue_text = pyqtSignal(str, str)  # speaker, line (may be mid-typewriter)
    dialogue_ready = pyqtSignal(str, str)  # speaker, line — OCR settled; safe to translate
    capture_error = pyqtSignal(str)  # human-readable problem description
    capture_state = pyqtSignal(str)  # one of the CaptureState values in service.py
    ocr_ready = pyqtSignal(bool)  # False while the recognition model is still loading
    ocr_progress = pyqtSignal(int)  # 0 = loading, 50 = one of two OCR models ready, 100 = ready, -1 = failed
