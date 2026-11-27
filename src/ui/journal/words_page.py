"""The journal's word lists: "Saved" and "All words".

Both tabs are the same page, filtered differently. Each row shows a word met in the game
(hanzi, pinyin, meaning), how many lines it appeared in, a button to hear it, and a star that
saves it as a flashcard (or takes it off the cards again).
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from src.i18n import t
from src.services.journal import Journal, JournalWord
from src.services.speech import WORD_SPEED, Speech
from src.theme import colors, fonts
from src.theme.colors import CATEGORY_COLORS
from src.ui.widgets.icon_button import IconButton
from src.ui.widgets.layout_util import clear_layout

# Showing thousands of rows at once would make the window slow to open; the search box finds
# the rest.
MAX_ROWS = 300


class WordRow(QWidget):
    """One journal word: hanzi, pinyin, meaning, times met, Listen and a save star."""

    def __init__(self, word: JournalWord, journal: Journal, speech: Speech | None):
        super().__init__()
        self.setObjectName("vocabRow")  # the rounded hover highlight from hud_style.py
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(40)

        surface = QLabel(word.surface)
        surface.setMinimumWidth(72)
        surface.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: 18px; font-weight: 500;"
            f"color: {CATEGORY_COLORS.get(word.category, colors.TEXT_PRIMARY)};"
        )
        pinyin = QLabel(word.pinyin)
        pinyin.setMinimumWidth(92)
        pinyin.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
        meaning = QLabel(word.meaning)
        meaning.setToolTip(word.meaning)
        # Ignored: a long meaning is cut at the row edge instead of widening the window.
        meaning.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        meaning.setStyleSheet(f"color: {colors.TEXT_PRIMARY}; font-size: 13px;")
        times = QLabel(f"×{word.encounters}")
        times.setToolTip(t("Times you met this word"))
        times.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 12px;")

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 6, 0)
        row.setSpacing(10)
        row.addWidget(surface)
        row.addWidget(pinyin)
        row.addWidget(meaning, 1)
        row.addWidget(times)

        if speech is not None:
            listen = IconButton("volume-2", t("Listen"))
            listen.clicked.connect(lambda: speech.speak(word.surface, WORD_SPEED))
            row.addWidget(listen)

        # The star is checked while the word is saved. Toggling it saves or unsaves.
        star = IconButton("star", t("Save vocabulary"))
        star.setCheckable(True)
        star.setChecked(word.saved)
        star.toggled.connect(lambda saved: journal.set_saved(word.surface, saved))
        row.addWidget(star)


class WordsPage(QWidget):
    """A scrolling list of journal words, optionally only the saved ones."""

    def __init__(self, journal: Journal, speech: Speech | None, saved_only: bool, parent=None):
        super().__init__(parent)
        self.journal = journal
        self.speech = speech
        self.saved_only = saved_only
        self.search = ""

        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(0, 0, 6, 0)
        self.rows.setSpacing(2)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(self.body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(area)

    def set_search(self, text: str) -> None:
        self.search = text
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the rows from the journal."""
        clear_layout(self.rows)

        words = self.journal.words(saved_only=self.saved_only, search=self.search)
        if not words:
            self.rows.addWidget(self.empty_message())
        for word in words[:MAX_ROWS]:
            self.rows.addWidget(WordRow(word, self.journal, self.speech))
        self.rows.addStretch(1)

    def empty_message(self) -> QLabel:
        """Say why the list is empty, and what to do about it."""
        if self.search.strip():
            text = t("No words match your search.")
        elif self.saved_only:
            text = t("No saved words yet. Click a word while you play, then press Save vocabulary.")
        else:
            text = t("No words yet. Words you meet while playing appear here.")
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 13px; padding: 12px 4px;")
        return label
