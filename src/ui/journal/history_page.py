"""A searchable record of dialogue, original text, and translations from the game."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from src.capture.languages import get_language
from src.i18n import t
from src.services.journal import DialogueRecord, Journal
from src.services.segment import pinyin_syllables, words
from src.theme import colors, fonts
from src.ui.widgets.icon_button import IconButton
from src.ui.widgets.layout_util import clear_layout
from src.ui.widgets.pronunciation_token import PronunciationToken

MAX_ROWS = 250


class HistoryRow(QFrame):
    """One dialogue encounter, with an action to turn it into a review card."""

    def __init__(self, record: DialogueRecord, journal: Journal, tone_coloring: bool):
        super().__init__()
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        speaker = QLabel(record.speaker or t("Unknown speaker"))
        speaker.setStyleSheet(f"color: {colors.ACCENT_GOLD}; font-size: 12px; font-weight: 600;")
        stamp = QLabel(record.seen_at.replace("T", " ")[:16])
        stamp.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 11px;")
        heading = QHBoxLayout()
        heading.addWidget(speaker, 1)
        heading.addWidget(stamp)

        original = QLabel(record.original)
        original.setWordWrap(True)
        original.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: 15px; color: {colors.TEXT_PRIMARY};"
        )
        self.content = QVBoxLayout()
        self.content.setContentsMargins(0, 0, 0, 0)
        self.content.setSpacing(5)
        self.content.addLayout(heading)
        self.content.addWidget(original)
        self.add_chinese_pronunciation(record.original, record.source_language, tone_coloring)

        if record.translation:
            translated = QLabel(record.translation)
            translated.setWordWrap(True)
            translated.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 13px;")
            self.content.addWidget(translated)
            self.add_chinese_pronunciation(record.translation, record.target_language, tone_coloring)

        save = IconButton("star", t("Save phrase"))
        save.setCheckable(True)
        save.setChecked(record.saved)
        save.toggled.connect(lambda checked: journal.set_dialogue_saved(record.id, checked))
        self.content.addWidget(save, 0, Qt.AlignmentFlag.AlignRight)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 9, 9)
        layout.setSpacing(5)
        layout.addLayout(self.content)

    def add_chinese_pronunciation(self, text: str, language: str, tone_coloring: bool) -> None:
        if not text or not language or not get_language(language).chinese:
            return
        syllables = tuple(syllable for word in words(text) for syllable in pinyin_syllables(word))
        if not syllables:
            return
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setText(PronunciationToken.format_pinyin(syllables, tone_coloring))
        label.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 12px;")
        self.content.addWidget(label)


class HistoryPage(QWidget):
    """Scrollable dialogue history with a search field owned by the journal window."""

    def __init__(self, journal: Journal, parent=None):
        super().__init__(parent)
        self.journal = journal
        self.search = ""
        self.tone_coloring = False
        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(0, 0, 6, 0)
        self.rows.setSpacing(8)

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

    def set_tone_coloring(self, enabled: bool) -> None:
        if self.tone_coloring != enabled:
            self.tone_coloring = enabled
            self.refresh()

    def refresh(self) -> None:
        clear_layout(self.rows)
        records = self.journal.dialogues(search=self.search)
        if not records:
            message = "No dialogue matches your search." if self.search.strip() else "Dialogue history will appear here after a line settles."
            empty = QLabel(t(message))
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 13px; padding: 12px 4px;")
            self.rows.addWidget(empty)
        for record in records[:MAX_ROWS]:
            self.rows.addWidget(HistoryRow(record, self.journal, self.tone_coloring))
        self.rows.addStretch(1)
