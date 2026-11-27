"""The annotated dialogue line: Chinese text with pinyin above each word.

This is the main content of the HUD's Dialogue tab (see `OverlayWindow.build_layout`
in `src/ui/overlay/window.py`), and is also reused as the live preview in the
Settings window. It takes a `DialogueLine` (see `src/models/dialogue.py`), whose
`tokens` are already segmented into words, and turns each `AnnotatedToken` into a
clickable `PronunciationToken` widget. The widgets are placed in a `FlowLayout`
so the sentence wraps like normal text when the HUD is narrow.

Clicking a word emits `vocab_clicked`, which the overlay window uses to open the
dictionary popup for that word.

Lines in any other game language have no pinyin or dictionary, so they are shown as one
plain wrapped label instead (see `show_plain`).
"""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from src.capture.languages import get_language
from src.models.dialogue import AnnotatedToken, DialogueLine, LearningMode
from src.models.settings import AppSettings
from src.theme import colors, fonts
from src.ui.widgets.flow_layout import FlowLayout
from src.ui.widgets.layout_util import clear_layout
from src.ui.widgets.pronunciation_token import PronunciationToken, PunctuationToken


# Font families that come first (before the Chinese stack) for plain-text lines in a language
# whose script the Chinese fonts draw with a mismatched weight. Both ship with macOS.
SCRIPT_FONTS = {
    "ja": '"Hiragino Sans", ',
    "ko": '"Apple SD Gothic Neo", ',
}


class AnnotatedDialogue(QWidget):
    """Shows one dialogue line as a wrapping row of word tokens (hanzi + pinyin).

    The widget is rebuilt from scratch whenever the line or the settings change;
    lines are short, so recreating a few dozen small widgets is cheap and keeps
    the code simple.
    """

    # Emitted when a word is clicked: (vocab_key, AnnotatedToken). Forwarded straight
    # from the clicked PronunciationToken; the overlay opens the dictionary popup.
    vocab_clicked = pyqtSignal(str, object)
    # Clicking the pinyin above a word speaks that word without opening its dictionary card.
    word_listen_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        """Build the empty widget: an inner container that owns the flow layout."""
        super().__init__(parent)
        # The tokens live in their own container widget so we can force its minimum
        # height (see fit_height) without fighting this widget's own layout.
        self.container = QWidget()
        # No horizontal gap: written Chinese has no spaces between words, so tokens
        # sit flush against each other. 6px separates wrapped lines.
        self.flow_layout = FlowLayout(self.container, h_spacing=0, v_spacing=6)
        # Lines in a language without pinyin (anything but Chinese) have nothing to put above
        # the words, so they are one ordinary wrapped label. Qt then breaks Japanese and Thai
        # lines in the right places, which a row of one-character tokens could not do.
        self.plain_label = QLabel()
        self.plain_label.setWordWrap(True)
        self.plain_label.hide()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.container)
        outer.addWidget(self.plain_label)
        # Word tokens currently shown, in order (standalone punctuation is not tracked).
        self.tokens: list[PronunciationToken] = []
        # The line being shown, kept so apply_settings can rebuild it with new settings.
        self.dialogue: DialogueLine | None = None

    def set_dialogue(self, line: DialogueLine, settings: AppSettings) -> None:
        """Show a new dialogue line using the given display settings."""
        self.dialogue = line
        self.rebuild(line.tokens, settings)

    def apply_settings(self, settings: AppSettings) -> None:
        """Re-render the current line (if any) after the user changes settings."""
        if self.dialogue:
            self.rebuild(self.dialogue.tokens, settings)

    def rebuild(self, tokens: list[AnnotatedToken], settings: AppSettings) -> None:
        """Replace the displayed tokens with new widgets built from `tokens`.

        Applies the learning mode (whether pinyin is visible, compact sizing),
        attaches punctuation to the word before it, and resizes to fit.
        """
        clear_layout(self.flow_layout)
        self.tokens.clear()
        if self.is_plain():
            self.show_plain(tokens, settings)
            return
        self.plain_label.hide()
        self.container.show()
        # Pinyin follows the user's "show pronunciation" toggle, except in Challenge
        # mode, which always hides it to test reading.
        show_pron = settings.show_pronunciation and settings.learning_mode not in (
            LearningMode.CHALLENGE,
        )
        # Immersion mode hides the translation, not the pinyin, so it simply follows the toggle.
        if settings.learning_mode == LearningMode.IMMERSION:
            show_pron = settings.show_pronunciation

        # Compact mode shrinks the hanzi by 4pt and the pinyin by 1pt. Pinyin never
        # goes below 12pt, the smallest size where tone marks stay readable.
        compact = settings.learning_mode == LearningMode.COMPACT
        orig_size = settings.original_font_size - (4 if compact else 0)
        pron_size = max(12, settings.pronunciation_font_size - (1 if compact else 0))

        for token in tokens:
            # Full-width CJK punctuation gets special handling instead of a word token.
            if len(token.text) == 1 and token.text in "，。！？、；：“”‘’（）":
                # Closing and mid-sentence marks are glued onto the previous word, so a
                # line can never wrap with a comma or full stop at the start of the next
                # row. Opening quotes/brackets (“‘（) belong to the word that follows,
                # so they (and punctuation with no word before it) stand alone.
                if self.tokens and token.text not in "“‘（":
                    self.tokens[-1].append_punctuation(token.text)
                else:
                    w = PunctuationToken(token.text, orig_size, pron_size=pron_size)
                    self.flow_layout.addWidget(w)
                continue
            w = PronunciationToken(
                token,
                original_size=orig_size,
                pron_size=pron_size,
                highlight=settings.vocabulary_highlighting,
                tone_coloring=settings.tone_coloring,
            )
            w.set_pronunciation_visible(show_pron)
            # Re-emit the token's click as our own signal so callers only connect once.
            w.clicked_token.connect(self.vocab_clicked.emit)
            w.word_listen_requested.connect(self.word_listen_requested.emit)
            self.flow_layout.addWidget(w)
            self.tokens.append(w)
        # Qt quirk: child widgets added after their parent is already visible stay
        # hidden until show() is called on them explicitly.
        for i in range(self.flow_layout.count()):
            self.flow_layout.itemAt(i).widget().show()
        self.flow_layout.invalidate()
        self.fit_height()

    def is_plain(self) -> bool:
        """True when the line is explicitly plain or uses a language without pinyin support."""
        if self.dialogue is None:
            return False
        return self.dialogue.plain_display or not get_language(self.dialogue.language).chinese

    def show_plain(self, tokens: list[AnnotatedToken], settings: AppSettings) -> None:
        """Show the line as plain wrapped text, in the dialogue font at the dialogue size."""
        size = settings.original_font_size - (4 if settings.learning_mode == LearningMode.COMPACT else 0)
        text = (
            self.dialogue.full_original
            if (self.dialogue is not None and self.dialogue.plain_display and self.dialogue.full_original)
            else "".join(token.text for token in tokens)
        )
        self.plain_label.setText(text)
        # The Chinese font stack does not carry kana or Hangul at the same weight, so those
        # lines start from a macOS font family designed for their script.
        family = SCRIPT_FONTS.get(self.dialogue.language if self.dialogue else "", "")
        self.plain_label.setStyleSheet(
            f"font-family: {family}{fonts.DIALOGUE_FONT}; font-size: {size}px; font-weight: 500;"
            f"color: {colors.TEXT_PRIMARY}; padding: 4px 4px 5px 4px;"
        )
        self.container.hide()
        self.plain_label.show()
        self.fit_height()

    def height_for(self, width: int) -> int:
        """Height the line needs at `width` pixels; used by the overlay to size the HUD."""
        if self.is_plain():
            return self.plain_label.heightForWidth(width)
        return self.flow_layout.heightForWidth(width)

    def fit_height(self) -> None:
        """Make the container tall enough for all wrapped rows at the current width.

        The surrounding QVBoxLayout does not ask the flow layout for height-for-width,
        so without this the wrapped rows would be clipped. Setting a minimum height
        forces the space to be reserved.
        """
        # Before the first real layout pass our width can be 0 or tiny, which would
        # put every word on its own row and give a huge height. 200px is a sane floor.
        width = max(self.width(), 200)
        if self.is_plain():
            # QLabel's heightForWidth includes its current minimum height. If the first layout
            # pass happened while the HUD was narrow, that old multi-line minimum would then
            # prevent a later wide layout from shrinking the label back down to one line.
            self.plain_label.setMinimumHeight(0)
            self.plain_label.setMinimumHeight(self.plain_label.heightForWidth(width))
            self.updateGeometry()
            return
        self.container.setMinimumHeight(self.flow_layout.heightForWidth(width))
        # Tell parent layouts our size hint changed so they re-lay out.
        self.updateGeometry()

    def resizeEvent(self, event) -> None:
        """A width change changes how many rows the words wrap onto, so refit."""
        super().resizeEvent(event)
        self.fit_height()
