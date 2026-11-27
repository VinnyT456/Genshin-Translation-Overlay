"""Small "● Live" style indicator showing whether screen capture is working.

Sits in the HUD's speaker row (src/ui/overlay/window.py). `OverlayWindow.refresh_status`
works out the state from the capture service and whether dialogue is on screen, then calls
`set_state`. The user can hide it with the "show status badge" setting.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from src.i18n import t
from src.theme import colors


class StatusBadge(QWidget):
    """Dot plus a one-word label for the capture state."""

    @staticmethod
    def state_look(state: str) -> tuple[str, str, str]:
        """(label, dot colour, tooltip) for a state name.

        The texts are English keys; `set_state` translates them with `t()`, so each one must
        also exist in the language catalogs under src/i18n/. Colours: green only when really
        reading dialogue, muted gold for "needs attention", faint grey for idle states.
        An unknown state raises KeyError.
        """
        return {
            "live": ("Live", colors.SUCCESS_GREEN, "Reading dialogue from Genshin"),
            "waiting": ("Waiting", colors.TEXT_FAINT, "No dialogue on screen"),
            "loading_ocr": (
                "Loading OCR",
                colors.ACCENT_GOLD_MUTED,
                "Text recognition is still starting. Dialogue will appear when it is ready.",
            ),
            "stalled": ("No video", colors.ACCENT_GOLD_MUTED, "No frames from Genshin. Keep the game in front"),
            "blocked": ("No access", colors.ACCENT_GOLD_MUTED, "Allow Screen Recording in System Settings, then restart"),
            "capture_unavailable": (
                "No capture",
                colors.ACCENT_GOLD_MUTED,
                "The live-capture backend is unavailable. Reinstall the app dependencies and restart.",
            ),
            "offline": ("Offline", colors.TEXT_FAINT, "Genshin Impact is not running"),
            "demo": ("Demo", colors.ACCENT_GOLD_MUTED, "Sample dialogue; capture is off"),
        }[state]

    def __init__(self, parent=None):
        """Build the dot + label row, starting in the "demo" state."""
        super().__init__(parent)
        # The dot is an empty label painted by its stylesheet: a 7x7 box with a 3px corner
        # radius renders as a small circle.
        self.dot = QLabel()
        self.dot.setFixedSize(7, 7)
        # Despite the name, this is the text label itself (not a factory function).
        self.make_label = QLabel()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.make_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_state("demo")  # placeholder until the HUD reports the real state

    def set_state(self, state: str) -> None:
        """Switch to `state` (one of the keys in `state_look`).

        Styles are re-applied each time so a changed accent colour or language is picked up.
        """
        text, color, tip = self.state_look(state)
        text, tip = t(text), t(tip)
        self.dot.setStyleSheet(f"background: {color}; border-radius: 3px;")
        self.make_label.setText(text)
        self.make_label.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
        self.setToolTip(tip)
