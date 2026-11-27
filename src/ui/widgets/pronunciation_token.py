"""One word of the Chinese dialogue line, drawn as "ruby" text: pinyin above, hanzi below.

`AnnotatedDialogue` (src/ui/widgets/annotated_dialogue.py) turns each `AnnotatedToken` of the
current `DialogueLine` into one of these widgets and drops them into a flow layout, so the line
wraps word by word. That annotated line is the Dialogue tab of the HUD (see
src/ui/overlay/window.py) and also the preview in the settings window.

Words the dictionary knows (`token.vocab_key` is set) are underlined in their category colour
and clickable; a click is forwarded up to the HUD, which opens the dictionary popup.
"""

from __future__ import annotations

from html import escape

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.models.dialogue import AnnotatedToken, VocabCategory
from src.services.segment import pinyin_syllables
from src.theme import colors
from src.theme.colors import CATEGORY_COLORS, TONE_COLORS
from src.i18n import t
from src.theme import fonts

# Full-width marks drawn only in the left part of their em box, so half the box can be clipped.
HALF_WIDTH_MARKS = frozenset("，。、．,.")


class SpeakableLabel(QLabel):
    """A compact label that emits a signal when its text is clicked."""

    clicked = pyqtSignal()

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


def rgba_css(hex_color: str, alpha: float) -> str:
    """Turn "#RRGGBB" plus an opacity (0..1) into a Qt stylesheet `rgba(r, g, b, a)` string.

    Used for the underline, which should be a faded version of the word's category colour.
    """
    h = hex_color.lstrip("#")
    # Each pair of hex digits is one 0..255 channel: RR, GG, BB.
    return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {alpha})"


class PronunciationToken(QWidget):
    """One word: pinyin above, hanzi below. Words with an entry are clickable.

    Layout (the outer row exists so trailing punctuation can be added beside the word):

        outer (QHBoxLayout)
          lay (QVBoxLayout)    pinyin label
                               hanzi label (coloured by category, maybe underlined)
          [PunctuationToken]   optional, added by `append_punctuation`
    """

    # Emitted on left click of a known word: (vocab_key, the AnnotatedToken itself).
    # AnnotatedDialogue re-emits it as `vocab_clicked`, which the HUD connects to its popup.
    clicked_token = pyqtSignal(str, object)
    word_listen_requested = pyqtSignal(str)

    def __init__(
        self,
        token: AnnotatedToken,
        original_size: int,
        pron_size: int,
        highlight: bool = True,
        tone_coloring: bool = False,
        parent=None,
    ):
        """Build the widget for `token`.

        `original_size` / `pron_size` are the hanzi and pinyin font sizes in px (from settings,
        already shrunk in Compact mode). `highlight` turns the vocabulary underline on;
        `tone_coloring` colours the pinyin by tone instead of using one neutral colour.
        """
        super().__init__(parent)
        self.token = token
        # The object name lets the hover rule below target only this widget, not its labels.
        # WA_StyledBackground is required for a plain QWidget to paint a stylesheet background.
        self.setObjectName("rubyToken")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # Small margins give the hover highlight some room around the text, and keep
        # neighbouring words from touching (the flow layout itself uses 0 spacing).
        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(0)
        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        outer.addLayout(lay)
        # Kept for `append_punctuation`, which needs the row and the sizes later.
        self.outer = outer
        self.original_size = original_size
        self.pron_size = pron_size

        # --- pinyin row ---
        # Color each syllable separately: a word can contain more than one tone.
        self.pinyin_syllables = pinyin_syllables(token.text)
        if not self.pinyin_syllables and token.pronunciation:
            self.pinyin_syllables = tuple(token.pronunciation.split()) or (token.pronunciation,)
        self.pinyin_html = self.format_pinyin(self.pinyin_syllables, tone_coloring)
        self.pinyin_tooltip = self.describe_tones(self.pinyin_syllables)
        self.pron = SpeakableLabel()
        self.pron.setTextFormat(Qt.TextFormat.RichText)
        self.pron.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.pron.setStyleSheet(
            f"font-family: {fonts.PINYIN_FONT}; font-size: {pron_size}px; color: {colors.TEXT_PINYIN};"
        )
        self.pron.setText(self.pinyin_html or " ")
        self.pron.setToolTip(
            "\n".join(filter(None, (self.pinyin_tooltip, t("Click pinyin to hear this word."))))
        )
        self.pron.clicked.connect(lambda: self.word_listen_requested.emit(token.text))

        # --- hanzi row ---
        # Text colour comes from the word's category (character, location, item...).
        cat_color = CATEGORY_COLORS.get(token.category.value, colors.TEXT_PRIMARY)
        clickable = bool(token.vocab_key)
        underline = ""
        if highlight and clickable:
            # Special categories get a clearly visible underline; ordinary dictionary words
            # only a faint one, so the line does not look like a wall of links.
            alpha = 0.55 if token.category != VocabCategory.ORDINARY else 0.16
            underline = f"border-bottom: 1px solid {rgba_css(cat_color, alpha)};"
        self.text_label = QLabel(token.text)
        self.text_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        # `padding-bottom: 1px` puts a hairline gap between the glyphs and the underline.
        self.text_label.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: {original_size}px;"
            f"font-weight: 500; color: {cat_color}; padding-bottom: 1px; {underline}"
        )

        lay.addWidget(self.pron)
        lay.addWidget(self.text_label)

        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(t("Look up"))
            # Rounded hover background on the whole token (pinyin + hanzi).
            self.setStyleSheet(
                f"QWidget#rubyToken {{ border-radius: 6px; background: transparent; }}"
                f"QWidget#rubyToken:hover {{ background: {colors.FILL_HOVER}; }}"
            )

    def append_punctuation(self, text: str) -> None:
        """Trailing CJK punctuation belongs to this word; it sits beside the hanzi, outside the underline.

        Attaching it here (instead of giving it its own slot in the flow layout) stops a line
        from wrapping between a word and its comma or full stop.
        """
        self.outer.addWidget(
            PunctuationToken(text, self.original_size, pron_size=self.pron_size)
        )

    @staticmethod
    def tone_number(syllable: str) -> str:
        """Read the tone from a pinyin mark; an unmarked syllable is neutral tone 5."""
        marks = {"āēīōūǖ": "1", "áéíóúǘ": "2", "ǎěǐǒǔǚ": "3", "àèìòùǜ": "4"}
        for character in syllable:
            for group, tone in marks.items():
                if character in group:
                    return tone
        return "5"

    @classmethod
    def format_pinyin(cls, syllables: tuple[str, ...], tone_coloring: bool) -> str:
        """Return readable rich text, assigning a tone color to every syllable when enabled."""
        pieces = []
        for syllable in syllables:
            safe = escape(syllable)
            if tone_coloring:
                color = TONE_COLORS[cls.tone_number(syllable)]
                pieces.append(f'<span style="color:{color}">{safe}</span>')
            else:
                pieces.append(safe)
        return "&thinsp;".join(pieces)

    @classmethod
    def describe_tones(cls, syllables: tuple[str, ...]) -> str:
        """Explain each syllable's tone when the learner hovers over its pinyin."""
        explanations = {
            "1": t("Tone 1 · high and level (55)"),
            "2": t("Tone 2 · rising (35)"),
            "3": t("Tone 3 · low, then rising (214)"),
            "4": t("Tone 4 · sharp fall (51)"),
            "5": t("Neutral tone · light and unstressed"),
        }
        return "\n".join(
            f"{syllable} — {explanations[cls.tone_number(syllable)]}"
            for syllable in syllables
        )

    def mousePressEvent(self, event) -> None:
        """Left click on a known word asks the HUD to show its dictionary entry."""
        if self.token.vocab_key and event.button() == Qt.MouseButton.LeftButton:
            self.clicked_token.emit(self.token.vocab_key, self.token)
        super().mousePressEvent(event)

    def set_pronunciation_visible(self, visible: bool) -> None:
        """Show or blank the pinyin (Challenge mode / "Show pinyin" off).

        Blanking to a space rather than hiding the label keeps the row height, so the hanzi
        do not jump up when pinyin is turned off.
        """
        self.pron.setText((self.pinyin_html or " ") if visible else " ")
        self.pron.setToolTip(self.pinyin_tooltip if visible else "")


class PunctuationToken(QWidget):
    """Full-width CJK punctuation sits at the left of its em box; clip the empty right half.

    Characters like "，" and "。" are as wide as a hanzi but the visible mark is drawn only in
    the left part of that box. At full width they would leave a big gap before the next word,
    so this widget is fixed to roughly half the font size.

    It copies the two-row structure of `PronunciationToken` (an invisible pinyin-height row,
    then the glyph with a transparent 1px bottom border) so its glyph lines up exactly with the
    hanzi next to it.
    """

    def __init__(self, text: str, size: int, parent=None, *, pron_size: int = 12):
        """`size` / `pron_size` must match the neighbouring tokens' hanzi and pinyin sizes."""
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)  # same as PronunciationToken's inner column
        # Empty stand-in for the pinyin row, in the pinyin font so it has the same height.
        spacer = QLabel(" ")
        spacer.setStyleSheet(f"font-family: {fonts.PINYIN_FONT}; font-size: {pron_size}px;")
        lbl = QLabel(text)
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft)
        # Same font, padding and (invisible) border as the hanzi label, for identical height.
        lbl.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: {size}px; font-weight: 500;"
            f"color: {colors.TEXT_PRIMARY}; padding-bottom: 1px;"
            "border-bottom: 1px solid transparent;"
        )
        lay.addWidget(spacer)
        lay.addWidget(lbl)
        # Marks that sit in the left of their em box (，。、．) are cut to ~55% of the em width,
        # which removes the empty right half. Others (？！：；…, brackets, quotes) fill more of
        # the box and would be clipped, so they keep the full width. Never narrower than 8px.
        compact = all(character in HALF_WIDTH_MARKS for character in text)
        self.setFixedWidth(max(8, int(size * (0.55 if compact else 1.0))))
