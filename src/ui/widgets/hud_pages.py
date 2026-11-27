"""Vocabulary and Breakdown tab pages for the HUD.

The HUD has three tabs, chosen in the header (see `header.py`). The Dialogue tab
is `AnnotatedDialogue`; this module provides the other two:

- `VocabularyPage`: one clickable row per word in the current line's
  `DialogueLine.vocabulary` (word, pinyin, meanings, category). Clicking a row opens
  the dictionary popup, just like clicking a word on the Dialogue tab.
- `BreakdownPage`: the line taken apart: a line overview, every word with pinyin and
  meanings, a literal reading, and the grammar patterns found.

Both pages are placed inside scroll areas in the overlay's QStackedWidget (see
`OverlayWindow.build_layout` in `src/ui/overlay/window.py`) and are refreshed via
`set_dialogue` every time a new line arrives.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from src.capture.languages import get_language
from src.i18n import t
from src.models.dialogue import DialogueLine, GrammarPattern, VocabularyEntry
from src.services.segment import has_hanzi, word_pinyin
from src.theme import colors
from src.theme.colors import CATEGORY_COLORS
from src.theme import fonts
from src.ui.widgets.layout_util import clear_layout
from src.ui.widgets.pronunciation_token import SpeakableLabel


def empty_label(text: str) -> QLabel:
    """A faint, wrapping placeholder label for when a page has nothing to show."""
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 13px; padding: 6px 0;")
    return lbl


def only_chinese_note(line: DialogueLine) -> QLabel | None:
    """The explanation shown instead of a word list when the line is not in Chinese.

    Pinyin, the dictionary and the grammar notes exist for Chinese only, so a French or
    Japanese line has nothing to list. Returns None for Chinese and for an empty line.
    """
    english_translation = line.language == "en" and has_hanzi(line.translation_natural)
    if line.full_original and not get_language(line.language).chinese and not english_translation:
        return empty_label(t("Word lists and breakdowns are only available for Chinese."))
    return None


def category_label(category: str) -> str:
    """Translated category name, e.g. game_term -> Game Term."""
    return t(category.replace("_", " ").title())


class VocabRow(QWidget):
    """One detailed row of the Vocabulary / Breakdown tabs. Clickable when `key` is set."""

    # Emitted on left click with the dictionary lookup key of this row's word.
    clicked = pyqtSignal(str)
    word_listen_requested = pyqtSignal(str)

    def __init__(
        self,
        key: str,
        surface: str,
        pron: str,
        meaning: str,
        category: str,
        *,
        detail: str = "",
        meta: str = "",
    ):
        """Build the row.

        `key` is what gets emitted on click (empty = not clickable), `surface` is the Chinese
        word, `pron` its pinyin, `meaning` the short gloss, `detail` further senses, `meta` a
        small line such as "noun · Location", and `category` colours the headword.
        """
        super().__init__()
        self.entry_key = key
        self.setObjectName("vocabRow")  # gives the rounded hover highlight in hud_style.py
        # Qt quirk: a plain QWidget subclass ignores stylesheet backgrounds unless this
        # attribute is set, so the :hover background would never show.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        if key:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(t("Open entry"))
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

        word = QLabel(surface)
        word.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: 17px; font-weight: 600;"
            f"color: {CATEGORY_COLORS.get(category, colors.TEXT_PRIMARY)};"
        )
        word.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        head.addWidget(word)
        if meta:
            badge = QLabel(meta)
            badge.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 11px;")
            head.addWidget(badge, 0, Qt.AlignmentFlag.AlignBaseline)
        head.addStretch(1)

        body = QVBoxLayout(self)
        body.setContentsMargins(8, 6, 8, 6)
        body.setSpacing(2)
        body.addLayout(head)

        if pron:
            p = SpeakableLabel(pron)
            p.setStyleSheet(f"color: {colors.TEXT_PINYIN}; font-size: 12px;")
            p.setToolTip(t("Click pinyin to hear this word."))
            p.clicked.connect(lambda: self.word_listen_requested.emit(surface))
            body.addWidget(p)

        if meaning:
            m = QLabel(meaning)
            m.setWordWrap(True)
            m.setStyleSheet(f"color: {colors.TEXT_PRIMARY}; font-size: 13px;")
            m.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            m.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.addWidget(m)

        if detail:
            d = QLabel(detail)
            d.setWordWrap(True)
            d.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
            d.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            d.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.addWidget(d)

    def mousePressEvent(self, event) -> None:
        """Emit `clicked` with this row's key on a left click when the row is linked."""
        if self.entry_key and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.entry_key)
        super().mousePressEvent(event)


def vocab_row_from_entry(entry: VocabularyEntry, *, show_details: bool = True) -> VocabRow:
    """A Vocabulary-tab row filled from a dictionary entry."""
    meta = category_label(entry.category.value)
    if entry.part_of_speech:
        meta = f"{entry.part_of_speech} · {meta}"
    return VocabRow(
        entry.surface,
        entry.surface,
        entry.pronunciation or "",
        entry.meaning,
        entry.category.value,
        detail=(entry.definition or "") if show_details else "",
        meta=meta,
    )


class VocabularyPage(QWidget):
    """The Vocabulary tab: a vertical list of detailed `VocabRow`s for the current line."""

    # Re-emitted from whichever VocabRow was clicked; carries the lookup key.
    vocab_clicked = pyqtSignal(str)
    word_listen_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        """Create the empty page; rows are added by set_dialogue."""
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(4)

    def set_dialogue(self, line: DialogueLine, *, show_details: bool = True) -> None:
        """Replace the list with the vocabulary of `line` (or a placeholder if none)."""
        clear_layout(self.lay)
        if not line.vocabulary:
            note = only_chinese_note(line)
            self.lay.addWidget(note or empty_label(t("No word list for this line yet.")))
        else:
            # For an English translation of Chinese dialogue, keep the translated sentence
            # visible here so the Chinese vocabulary has clear context.
            if line.language == "en" and has_hanzi(line.translation_natural):
                self.lay.addWidget(section_label(t("English translation")))
                self.lay.addWidget(body_label(line.full_original, primary=True))
                self.lay.addWidget(section_label(t("Chinese source words")))
            count = QLabel(t("{n} words in this line").format(n=len(line.vocabulary)))
            count.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 11px; padding: 2px 2px 4px;")
            self.lay.addWidget(count)
            for entry in line.vocabulary:
                row = vocab_row_from_entry(entry, show_details=show_details)
                row.clicked.connect(self.vocab_clicked)
                row.word_listen_requested.connect(self.word_listen_requested.emit)
                self.lay.addWidget(row)
        # Pushes the rows to the top when the page is taller than its content.
        self.lay.addStretch(1)


def section_label(text: str) -> QLabel:
    """A small heading that separates the parts of the Breakdown tab."""
    label = QLabel(text)
    label.setStyleSheet(
        f"color: {colors.TEXT_FAINT}; font-size: 11px; font-weight: 600; padding: 8px 0 2px 2px;"
    )
    return label


def body_label(text: str, *, primary: bool = False, selectable: bool = True) -> QLabel:
    """Wrapping secondary (or primary) text used in overview / literal blocks."""
    label = QLabel(text)
    label.setWordWrap(True)
    color = colors.TEXT_PRIMARY if primary else colors.TEXT_SECONDARY
    size = 14 if primary else 13
    family = f"font-family: {fonts.DIALOGUE_FONT}; " if primary else ""
    label.setStyleSheet(f"{family}color: {color}; font-size: {size}px; padding-left: 2px;")
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class BreakdownPage(QWidget):
    """The Breakdown tab: why the sentence means what it does.

    Parts, each shown only when there is something to say:
        This line     the full sentence, and the natural translation when present
        Word by word  every word with pinyin, senses and category
        Word for word dictionary glosses strung together
        Grammar       patterns found in the line with notes and examples
    """

    # Emitted with the dictionary key of a clicked word (see `OverlayWindow.on_vocab_click`).
    vocab_clicked = pyqtSignal(str)
    word_listen_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        """Create the empty page; `set_dialogue` fills it for each new line."""
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(4)

    def set_dialogue(
        self,
        line: DialogueLine,
        *,
        show_details: bool = True,
        show_grammar: bool = True,
    ) -> None:
        """Rebuild the page for `line`."""
        clear_layout(self.lay)
        if not line.segments and not line.grammar and not line.full_original:
            note = only_chinese_note(line)
            self.lay.addWidget(note or empty_label(t("No breakdown for this line yet.")))
            self.lay.addStretch(1)
            return

        if line.full_original:
            self.lay.addWidget(section_label(t("This line")))
            self.lay.addWidget(body_label(line.full_original, primary=True))
            known = sum(1 for segment in line.segments if segment.known)
            if line.segments:
                stats = t("{known} of {total} words in the dictionary").format(
                    known=known, total=len(line.segments)
                )
                self.lay.addWidget(body_label(stats, selectable=False))
            # Natural reading sits under the overview when the HUD already has a translation.
            if line.translation_natural and line.translation_natural != line.full_original:
                self.lay.addSpacing(10)
                source_label = (
                    "Original game text"
                    if line.language == "en" and has_hanzi(line.translation_natural)
                    else "Natural reading"
                )
                self.lay.addWidget(section_label(t(source_label)))
                self.lay.addWidget(body_label(line.translation_natural))

        if line.language == "en" and line.segments and has_hanzi(line.translation_natural):
            self.lay.addWidget(section_label(t("Chinese source words")))

        if line.segments:
            self.lay.addWidget(section_label(t("Word by word")))
            for segment in line.segments:
                meta = category_label(segment.category.value) if segment.known else t("Not in dictionary")
                if len(segment.word) > 1:
                    meta = f"{meta} · {t('{n} characters').format(n=len(segment.word))}"
                row = VocabRow(
                    segment.word if segment.known else "",
                    segment.word,
                    segment.pronunciation or "",
                    segment.meaning or "—",
                    segment.category.value,
                    detail=(segment.detail or "") if show_details else "",
                    meta=meta,
                )
                if segment.known:
                    row.clicked.connect(self.vocab_clicked)
                row.word_listen_requested.connect(self.word_listen_requested.emit)
                self.lay.addWidget(row)

        if line.translation_literal:
            self.lay.addWidget(section_label(t("Word for word")))
            self.lay.addWidget(body_label(line.translation_literal))

        if line.grammar and show_grammar:
            self.lay.addWidget(section_label(t("Grammar")))
            for note in line.grammar:
                self.lay.addWidget(grammar_note(note))

        self.lay.addStretch(1)


def grammar_note(note: GrammarPattern) -> QWidget:
    """One grammar pattern: the pattern, what it means, why, and an example."""
    card = QWidget()
    lay = QVBoxLayout(card)
    lay.setContentsMargins(2, 4, 2, 8)
    lay.setSpacing(3)

    pattern = QLabel(note.pattern)
    pattern.setStyleSheet(
        f"font-family: {fonts.DIALOGUE_FONT}; color: {colors.ACCENT_GOLD}; font-size: 15px; font-weight: 600;"
    )
    pattern.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    meaning = QLabel(note.meaning)
    meaning.setWordWrap(True)
    meaning.setStyleSheet(f"color: {colors.TEXT_PRIMARY}; font-size: 13px;")
    lay.addWidget(pattern)
    lay.addWidget(meaning)

    if note.explanation:
        explanation = QLabel(note.explanation)
        explanation.setWordWrap(True)
        explanation.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
        lay.addWidget(explanation)
    if note.examples:
        lay.addWidget(section_label(t("Examples")))
        for example in note.examples:
            lay.addWidget(ExampleRow(example))
    return card


class ExampleRow(QWidget):
    """One example sentence on the Grammar tab: hanzi on the left, pinyin on the right."""

    def __init__(self, text: str):
        """Build the row for the example sentence `text`."""
        super().__init__()
        hanzi = QLabel(text)
        # Selectable so the user can copy the example (e.g. into a flashcard app).
        hanzi.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        hanzi.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; color: {colors.TEXT_PRIMARY}; font-size: 15px;"
        )
        pron = QLabel(word_pinyin(text))
        pron.setStyleSheet(f"color: {colors.TEXT_PINYIN}; font-size: 13px;")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        row.addWidget(hanzi)
        row.addWidget(pron, 1)  # pinyin takes the remaining width
