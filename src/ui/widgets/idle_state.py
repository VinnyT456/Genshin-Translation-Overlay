"""What the HUD shows while there is no dialogue on screen.

No box, no illustration: just the app's own four-pointed star with a short line next to it.
It is split in two so the HUD stays compact:

    banner   ✦  Waiting for dialogue…       sits in the speaker row, on the left, where the
                                            speaker's name appears once someone talks
    hint        Allow Screen Recording...   the widget itself: a dimmer line under the row,
                                            only when capture has a problem

While it is simply waiting, the star breathes slowly (fades in and out) so the HUD feels
alive. When capture has a problem the star stops and the hint says what to do:

    ✦  No access
       Allow Screen Recording in System Settings, then restart

The text follows the capture state (the same state names as `StatusBadge`).

Used by `OverlayWindow` (src/ui/overlay/window.py), which places `banner` in the speaker row
and shows both parts instead of the annotated line whenever the current line is empty.
"""

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.i18n import t
from src.theme import colors
from src.ui.widgets.icons import star_mark

STAR_SIZE = 14
# The star fades between these opacities, and one full fade in and out takes this long.
BREATH_LOW, BREATH_HIGH = 0.3, 0.95
BREATH_MS = 2600
# The hint starts where the title text starts: 2px margin + star + the gap between them.
HINT_INDENT = 26

# What is shown for each capture state: (title, hint, is it a problem?). Texts are English
# keys that must exist in the catalogs under src/i18n/, because they are translated with
# `t()`. An empty hint means the second line is not shown at all.
MESSAGES = {
    "waiting": ("Waiting for dialogue…", "", False),
    "live": ("Waiting for dialogue…", "", False),
    "demo": ("Waiting for dialogue…", "", False),
    "loading_ocr": (
        "Loading text recognition…",
        "First launch can take about half a minute",
        False,
    ),
    "stalled": ("No video", "No frames from Genshin. Keep the game in front", True),
    "blocked": ("No access", "Allow Screen Recording in System Settings, then restart", True),
    "capture_unavailable": (
        "No capture",
        "The live-capture backend is unavailable. Reinstall the app dependencies and restart.",
        True,
    ),
    "offline": ("Offline", "Genshin Impact is not running", True),
}


class IdleState(QWidget):
    """A star and one or two lines of quiet text."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = "waiting"
        # The star and title live in their own widget, which the window puts in the speaker
        # row. This widget (the hint) goes under the row and is empty unless something is wrong.
        self.banner = QWidget()

        # The star. It is the only thing that animates, through an opacity effect on its label.
        self.mark = QLabel()
        self.mark.setFixedSize(STAR_SIZE, STAR_SIZE)
        self.breath_effect = QGraphicsOpacityEffect(self.mark)
        self.mark.setGraphicsEffect(self.breath_effect)

        # Slow in-out fade, repeated for as long as the widget is visible and nothing is wrong.
        self.breath = QPropertyAnimation(self.breath_effect, b"opacity", self)
        self.breath.setDuration(BREATH_MS)
        self.breath.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.breath.setKeyValueAt(0.0, BREATH_LOW)
        self.breath.setKeyValueAt(0.5, BREATH_HIGH)
        self.breath.setKeyValueAt(1.0, BREATH_LOW)
        self.breath.setLoopCount(-1)  # forever

        self.title = QLabel()
        self.hint = QLabel()
        self.hint.setWordWrap(True)

        banner_row = QHBoxLayout(self.banner)
        banner_row.setContentsMargins(2, 0, 0, 0)
        banner_row.setSpacing(HINT_INDENT - STAR_SIZE - 2)
        banner_row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignVCenter)
        banner_row.addWidget(self.title, 1, Qt.AlignmentFlag.AlignVCenter)

        # The hint lines up under the title text, not under the star.
        hint_layout = QVBoxLayout(self)
        hint_layout.setContentsMargins(HINT_INDENT, 0, 0, 2)
        hint_layout.addWidget(self.hint)

        self.refresh()

    def setVisible(self, visible: bool) -> None:
        """The banner (in the speaker row) shows and hides together with the hint."""
        self.banner.setVisible(visible)  # first, so the breathing check in showEvent sees it
        super().setVisible(visible)

    def set_state(self, state: str) -> None:
        """Show the message for a capture state (a key of `MESSAGES`; unknown ones are ignored)."""
        if state in MESSAGES:
            self.state = state
        self.refresh()

    def refresh(self) -> None:
        """Re-apply text, language and colours. Cheap, so it runs on every HUD refresh."""
        title, hint, is_problem = MESSAGES[self.state]
        self.title.setText(t(title))
        self.hint.setText(t(hint) if hint else "")
        self.hint.setVisible(bool(hint))
        self.updateGeometry()  # the hint appears and disappears, so the height changes

        # Waiting: the accent colour, softly pulsing. Problem: grey and still.
        star_color = colors.TEXT_FAINT if is_problem else colors.ACCENT_GOLD
        self.mark.setPixmap(star_mark(star_color, STAR_SIZE))
        self.title.setStyleSheet(
            f"color: {colors.TEXT_FAINT if not is_problem else colors.TEXT_SECONDARY};"
            " font-size: 13px; background: transparent;"
        )
        self.hint.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 12px; background: transparent;")
        self.update_breathing()

    def update_breathing(self) -> None:
        """Pulse only while visible and waiting; otherwise hold still at full opacity."""
        is_problem = MESSAGES[self.state][2]
        if self.banner.isVisible() and not is_problem:
            if self.breath.state() != QPropertyAnimation.State.Running:
                self.breath.start()
        else:
            self.breath.stop()
            self.breath_effect.setOpacity(1.0)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.update_breathing()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.update_breathing()  # no point animating while hidden

    def height_for(self, width: int) -> int:
        """Height at `width` pixels: 0 while waiting (no hint), else the wrapped hint's height."""
        if self.hint.isHidden():
            return 0
        layout = self.layout()
        return max(layout.heightForWidth(width), layout.sizeHint().height())
