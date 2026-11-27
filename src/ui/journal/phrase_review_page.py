"""Spaced review for saved whole-dialogue phrases."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from src.capture.languages import get_language
from src.i18n import t
from src.models.settings import SettingsStore
from src.services.journal import DialogueRecord, Journal
from src.services.segment import pinyin_syllables, words
from src.services.speech import SENTENCE_SPEED, Speech, speed_from_percent, supports_language
from src.theme import colors, fonts
from src.ui.widgets.pronunciation_token import PronunciationToken


class PhraseReviewPage(QWidget):
    """Ask the learner to recall the Chinese side of a saved dialogue sentence."""

    def __init__(self, journal: Journal, store: SettingsStore, speech: Speech | None, parent=None):
        super().__init__(parent)
        self.journal = journal
        self.store = store
        self.speech = speech
        self.queue: list[DialogueRecord] = []
        self.revealed = False
        self.answer_to_speak = ""
        self.answer_language = "zh-Hans"

        self.progress = QLabel()
        self.progress.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 12px;")
        self.prompt = QLabel()
        self.prompt.setWordWrap(True)
        self.prompt.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
        self.front = QLabel()
        self.front.setWordWrap(True)
        self.front.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: 22px; color: {colors.TEXT_PRIMARY};"
        )
        self.answer_text = QLabel()
        self.answer_text.setWordWrap(True)
        self.answer_text.setStyleSheet(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: 23px; font-weight: 600;"
            f"color: {colors.ACCENT_GOLD};"
        )
        self.answer_pinyin = QLabel()
        self.answer_pinyin.setWordWrap(True)
        self.answer_pinyin.setTextFormat(Qt.TextFormat.RichText)
        self.answer_pinyin.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 13px;")
        self.answer_other = QLabel()
        self.answer_other.setWordWrap(True)
        self.answer_other.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 13px;")
        self.listen_btn = QPushButton(t("Listen to the sentence"))
        self.listen_btn.setObjectName("secondary")
        self.listen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.listen_btn.setVisible(speech is not None)
        self.listen_btn.clicked.connect(self.listen)

        self.answer = QWidget()
        answer_layout = QVBoxLayout(self.answer)
        answer_layout.setContentsMargins(0, 6, 0, 0)
        answer_layout.setSpacing(5)
        for widget in (self.answer_text, self.answer_pinyin, self.answer_other, self.listen_btn):
            answer_layout.addWidget(widget)

        self.card = QFrame()
        self.card.setObjectName("card")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(22, 18, 22, 20)
        card_layout.setSpacing(9)
        card_layout.addWidget(self.progress)
        card_layout.addWidget(self.prompt)
        card_layout.addWidget(self.front)
        card_layout.addWidget(self.answer)

        self.show_btn = QPushButton(t("Show answer"))
        self.again_btn = QPushButton(t("Again"))
        self.good_btn = QPushButton(t("Good"))
        for button in (self.show_btn, self.again_btn, self.good_btn):
            button.setObjectName("secondary")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(34)
        self.show_btn.clicked.connect(self.reveal)
        self.again_btn.clicked.connect(lambda: self.grade(False))
        self.good_btn.clicked.connect(lambda: self.grade(True))
        buttons = QHBoxLayout()
        buttons.addWidget(self.show_btn, 1)
        buttons.addWidget(self.again_btn, 1)
        buttons.addWidget(self.good_btn, 1)

        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet(f"color: {colors.TEXT_FAINT}; font-size: 14px; padding: 24px 4px;")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)
        outer.addWidget(self.card)
        outer.addLayout(buttons)
        outer.addWidget(self.empty)
        outer.addStretch(1)
        self.show_card()

    def refresh(self) -> None:
        if not self.queue:
            self.queue = self.journal.due_dialogues()
            self.revealed = False
            self.show_card()

    def retranslate(self) -> None:
        self.show_btn.setText(t("Show answer"))
        self.again_btn.setText(t("Again"))
        self.good_btn.setText(t("Good"))
        self.listen_btn.setText(t("Listen to the sentence"))
        self.show_card()

    def reveal(self) -> None:
        self.revealed = True
        self.show_card()

    def grade(self, remembered: bool) -> None:
        if not self.queue:
            return
        record = self.queue.pop(0)
        self.journal.grade_dialogue(record.id, remembered)
        if not remembered:
            self.queue.append(record)
        self.revealed = False
        self.show_card()

    def show_card(self) -> None:
        has_card = bool(self.queue)
        for widget in (self.card, self.show_btn, self.again_btn, self.good_btn):
            widget.setVisible(has_card)
        self.empty.setVisible(not has_card)
        if not has_card:
            has_saved = bool(self.journal.dialogues(saved_only=True))
            self.empty.setText(
                t("Nothing to review right now.")
                if has_saved
                else t("Save a dialogue line from History to practise full sentences here.")
            )
            return

        record = self.queue[0]
        source_is_chinese = get_language(record.source_language).chinese
        target_is_chinese = bool(record.target_language) and get_language(record.target_language).chinese
        if target_is_chinese:
            front = record.original
            answer = record.translation
            other = ""
            self.answer_language = (
                "zh-Hant" if record.target_language == "zh-Hant" or self.store.current.translation_traditional
                else "zh-Hans"
            )
        elif source_is_chinese:
            front = record.translation or t("Recall the meaning of this sentence.")
            answer = record.original
            other = ""
            self.answer_language = record.source_language
        else:
            front = record.original
            answer = record.translation
            other = ""
            self.answer_language = record.target_language or record.source_language or "en"

        self.progress.setText(f"{len(self.queue)} {t('left')}")
        answer_is_chinese = source_is_chinese if not target_is_chinese else True
        self.prompt.setText(
            t("Recall the Chinese sentence, then reveal it.")
            if answer_is_chinese
            else t("Recall the translated sentence, then reveal it.")
        )
        self.front.setText(front)
        self.answer.setVisible(self.revealed)
        self.show_btn.setVisible(not self.revealed)
        self.again_btn.setVisible(self.revealed)
        self.good_btn.setVisible(self.revealed)
        if self.revealed:
            self.answer_text.setText(answer or t("Translation not available yet."))
            chinese = answer if (target_is_chinese or source_is_chinese) else ""
            self.answer_to_speak = answer
            syllables = tuple(s for word in words(chinese) for s in pinyin_syllables(word))
            self.answer_pinyin.setText(
                PronunciationToken.format_pinyin(syllables, self.store.current.tone_coloring)
            )
            self.answer_pinyin.setVisible(bool(syllables))
            self.answer_other.setText(other)
            self.answer_other.setVisible(bool(other))
            self.listen_btn.setVisible(
                self.speech is not None and bool(answer) and supports_language(self.answer_language)
            )
        else:
            self.answer_to_speak = ""
            self.listen_btn.hide()

    def listen(self) -> None:
        if self.speech is not None and self.answer_to_speak:
            record = self.queue[0] if self.queue else None
            self.speech.speak(
                self.answer_to_speak,
                speed_from_percent(self.store.current.tts_speed) or SENTENCE_SPEED,
                self.answer_language,
                speaker_name=record.speaker if record else "",
                voice_gender=self.store.current.tts_voice_gender,
            )
