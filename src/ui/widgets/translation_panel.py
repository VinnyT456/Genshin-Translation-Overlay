"""The bottom line under the dialogue: the original game text, or a status note.

Lives at the bottom of the HUD's Dialogue tab (src/ui/overlay/window.py) and in the settings
window's preview. The HUD puts the original game text here while the selected-language line is
above it, including while a translation is pending.

Immersion / Challenge hide the translation (the main line), not this panel. The "Show translation"
button lives here so it sits under the empty main area; `OverlayWindow` turns it on and off.
The panel itself never conceals the original text.

Reveal flow:
    - `reset_reveal()` is called by the HUD when a new line arrives or the mode changes.
    - The button emits `reveal_requested`; the HUD reveals the translation and redraws.
    - The HUD's auto-reveal timer can also reveal after N seconds.
"""

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from src.i18n import t
from src.models.dialogue import DialogueLine
from src.models.settings import AppSettings
from src.theme import colors
from src.services.translation.config import PREPARE_COMMAND
from src.theme.hud_style import translation_text_style
from src.ui.widgets.icons import line_icon


# What the translator is doing, as the HUD reports it (`OverlayWindow`). "" and "ready" mean
# there is nothing to say.
INITIALIZING = "initializing"  # the model is still loading
TRANSLATING = "translating"  # a request is out
CACHED = "cached"  # the shown translation came from the cache
UNAVAILABLE = "unavailable"  # no model: it has not been prepared
ERROR = "error"  # the model failed on this line


class TranslationPanel(QWidget):
    """Original game text under the translated line, plus the reveal button for Immersion/Challenge."""

    # The user clicked "Show translation". The owner decides how to reveal the translated line.
    reveal_requested = pyqtSignal()

    def __init__(self, parent=None):
        """Build the text label and the reveal button. Starts revealed and with no text."""
        super().__init__(parent)
        # The original game text (or a status placeholder). Selectable so the player can copy it.
        self.natural = QLabel()
        self.natural.setWordWrap(True)
        self.natural.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # A faint line under the text for the translator's state ("Cached", "failed"...).
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.hide()

        # Shown by the HUD while the translation is concealed. Styled by `QPushButton#revealBtn`.
        self.reveal_btn = QPushButton("Show translation")
        self.reveal_btn.setObjectName("revealBtn")
        self.reveal_btn.setIcon(line_icon("eye", colors.TEXT_SECONDARY, 14))
        self.reveal_btn.setIconSize(QSize(14, 14))
        self.reveal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reveal_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.reveal_btn.clicked.connect(self.reveal_requested.emit)
        self.reveal_btn.hide()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.reveal_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.natural)
        lay.addWidget(self.status)
        self.revealed = True  # has the player revealed the translation for the current line?
        self.has_text = False  # is there real bottom text (the original), not a placeholder?
        self.state = ""  # what the translator is doing, see the constants above
        self.state_detail = ""  # the reason, shown as a tooltip
        self.concealed = False  # True while translation is hidden; the HUD sets this

    def set_status(self, state: str, detail: str = "") -> None:
        """Remember what the translator is doing. The next `set_dialogue` shows it."""
        self.state, self.state_detail = state, detail

    def set_dialogue(self, line: DialogueLine, settings: AppSettings) -> None:
        """Show the bottom text for `line`, or a grey placeholder when there is none yet."""
        self.has_text = bool(line.translation_natural)
        if self.has_text:
            text = line.translation_natural  # the original game text once translation is the main line
        elif not line.full_original:
            text = t("Waiting for dialogue…")
        elif self.state == TRANSLATING:
            text = t("Translating…")
        elif self.state == INITIALIZING:
            text = t("Loading translation model…")
        elif self.state == UNAVAILABLE:
            text = t("Translation unavailable")
        elif self.state == ERROR:
            text = t("Translation failed")
        elif line.full_original:
            text = line.full_original  # OCR line while translation is still pending
        else:
            text = t("Translation not available yet.")
        self.natural.setText(text)
        self.natural.setToolTip(
            f"Literal: {line.translation_literal}"
            if line.translation_literal
            else (self.state_detail if self.state in (UNAVAILABLE, ERROR) else "")
        )
        self.apply_settings(settings)

    def apply_settings(self, settings: AppSettings) -> None:
        """Apply font size and language. The original text is never concealed here."""
        self.reveal_btn.setText(t("Show translation"))
        style = translation_text_style(settings.translation_font_size)
        if not self.has_text:
            style += f"color: {colors.TEXT_FAINT};"
        self.natural.setStyleSheet(style)
        # The original (or placeholder) always stays visible; the HUD toggles the reveal button.
        self.natural.setVisible(True)
        self.apply_status()

    def apply_status(self) -> None:
        """The faint note under the text. Only states worth knowing about show anything."""
        note = ""
        if self.has_text and self.state == CACHED:
            note = t("Cached")
        elif self.state == UNAVAILABLE:
            note = f"{t('Prepare it once with:')} {self.preparation_command() or PREPARE_COMMAND}"
        elif self.state == ERROR and self.state_detail:
            detail = " ".join(self.state_detail.split())
            command = self.preparation_command()
            if command:
                note = f"{t('Prepare it once with:')} {command}"
            else:
                note = detail if len(detail) <= 150 else detail[:147] + "…"
        self.status.setText(note)
        self.status.setToolTip(self.state_detail)
        self.status.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 11px; padding-top: 2px;")
        self.status.setVisible(bool(note))

    def preparation_command(self) -> str:
        """Keep the exact pair command visible when a missing model caused the error."""
        marker = "uv run --no-dev --group models python scripts/prepare_translation_model.py"
        position = self.state_detail.find(marker)
        return self.state_detail[position:].strip() if position >= 0 else ""

    @property
    def is_revealed(self) -> bool:
        """Read-only view of `revealed`; the HUD uses it to decide whether to arm auto-reveal."""
        return self.revealed

    def set_translation_concealed(self, concealed: bool) -> None:
        """Show or hide the reveal button. Called when Immersion hides the translation."""
        self.concealed = concealed
        self.reveal_btn.setVisible(concealed)

    def reveal(self) -> None:
        """Mark the translation as revealed. The HUD redraws the main line afterward."""
        self.revealed = True
        self.concealed = False
        self.reveal_btn.hide()

    def reset_reveal(self) -> None:
        """Mark the translation as hidden again (new line, or switched into a hiding mode)."""
        self.revealed = False
