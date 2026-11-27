"""The journal's flashcard review.

Cards are made from real dialogue: the sentence a saved word was met in, with the word blanked
out. The player remembers the word, presses "Show answer", and says whether they got it:

    Again   the card goes back to the start of the schedule and returns later in this session
    Good    the word moves up a box and comes back after a longer wait

The schedule itself lives in `services/journal.py`; this page only runs one session.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from src.i18n import t
from src.services.journal import Card, Journal
from src.services.segment import word_pinyin
from src.services.speech import SENTENCE_SPEED, WORD_SPEED, Speech
from src.theme import colors, fonts


def make_label(style: str, wrap: bool = True) -> QLabel:
    label = QLabel()
    label.setWordWrap(wrap)
    label.setStyleSheet(style)
    return label


class ReviewPage(QWidget):
    """Runs a review session over the cards that are due."""

    def __init__(self, journal: Journal, speech: Speech | None, parent=None):
        super().__init__(parent)
        self.journal = journal
        self.speech = speech
        self.queue: list[Card] = []  # cards still to go; the first one is on screen
        self.total = 0  # cards in this session, for the progress text
        self.revealed = False

        # --- the card ---
        self.progress = make_label(f"color: {colors.TEXT_FAINT}; font-size: 12px;", wrap=False)
        self.prompt = make_label(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
        self.front = make_label(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: 24px; color: {colors.TEXT_PRIMARY};"
        )
        self.answer_word = make_label(
            f"font-family: {fonts.DIALOGUE_FONT}; font-size: 30px; font-weight: 600;"
            f"color: {colors.ACCENT_GOLD};"
        )
        self.answer_pinyin = make_label(f"color: {colors.TEXT_SECONDARY}; font-size: 14px;")
        self.answer_meaning = make_label(f"color: {colors.TEXT_PRIMARY}; font-size: 15px;")
        self.answer_sentence = make_label(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")

        self.listen_word = QPushButton(t("Listen to the word"))
        self.listen_sentence = QPushButton(t("Listen to the sentence"))
        for button in (self.listen_word, self.listen_sentence):
            button.setObjectName("secondary")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setVisible(speech is not None)
        self.listen_word.clicked.connect(self.on_listen_word)
        self.listen_sentence.clicked.connect(self.on_listen_sentence)
        listen_row = QHBoxLayout()
        listen_row.addWidget(self.listen_word)
        listen_row.addWidget(self.listen_sentence)
        listen_row.addStretch(1)

        # Everything that is only visible once the answer is shown.
        self.answer = QWidget()
        answer_layout = QVBoxLayout(self.answer)
        answer_layout.setContentsMargins(0, 8, 0, 0)
        answer_layout.setSpacing(4)
        for widget in (self.answer_word, self.answer_pinyin, self.answer_meaning, self.answer_sentence):
            answer_layout.addWidget(widget)
        answer_layout.addLayout(listen_row)

        self.card = QFrame()
        self.card.setObjectName("card")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(22, 16, 22, 20)
        card_layout.setSpacing(8)
        card_layout.addWidget(self.progress)
        card_layout.addWidget(self.prompt)
        card_layout.addWidget(self.front)
        card_layout.addWidget(self.answer)

        # --- buttons ---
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

        # --- nothing to review ---
        self.empty = make_label(f"color: {colors.TEXT_FAINT}; font-size: 14px; padding: 24px 4px;")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)
        outer.addWidget(self.card)
        outer.addLayout(buttons)
        outer.addWidget(self.empty)
        outer.addStretch(1)
        self.show_card()

    # ----- a session -----

    def refresh(self) -> None:
        """Start a session when none is running (and cards are due); never interrupt one."""
        if not self.queue:
            self.queue = self.journal.due_cards()
            self.total = len(self.queue)
            self.revealed = False
            self.show_card()

    def reveal(self) -> None:
        self.revealed = True
        self.show_card()

    def grade(self, remembered: bool) -> None:
        """Record the answer for the card on screen and move to the next one."""
        if not self.queue:
            return
        card = self.queue.pop(0)
        self.journal.grade(card.word.surface, remembered)
        if not remembered:
            # A forgotten card comes back at the end of this session, with a fresh sentence.
            self.queue.append(self.journal.make_card(card.word))
        self.revealed = False
        self.show_card()

    # ----- drawing -----

    def show_card(self) -> None:
        """Show the front or back of the first card, or the "nothing to review" message."""
        has_card = bool(self.queue)
        for widget in (self.card, self.show_btn, self.again_btn, self.good_btn):
            widget.setVisible(has_card)
        self.empty.setVisible(not has_card)
        if not has_card:
            saved, _, _ = self.journal.counts()
            self.empty.setText(
                t("Nothing to review right now.")
                if saved
                else t("Save words while you play and they will turn into flashcards here.")
            )
            return

        card = self.queue[0]
        word = card.word
        self.progress.setText(f"{len(self.queue)} {t('left')}")
        self.prompt.setText(t("Fill in the blank") if card.has_sentence else t("Which word means this?"))
        self.front.setText(card.front)

        self.answer.setVisible(self.revealed)
        self.show_btn.setVisible(not self.revealed)
        self.again_btn.setVisible(self.revealed)
        self.good_btn.setVisible(self.revealed)
        if self.revealed:
            self.answer_word.setText(word.surface)
            self.answer_pinyin.setText(word.pinyin)
            self.answer_meaning.setText(word.meaning)
            self.answer_sentence.setVisible(card.has_sentence)
            if card.has_sentence:
                self.answer_sentence.setText(f"{card.sentence}\n{word_pinyin(card.sentence)}")
            self.listen_sentence.setVisible(self.speech is not None and card.has_sentence)

    # ----- voice -----

    def on_listen_word(self) -> None:
        if self.speech is not None and self.queue:
            self.speech.speak(self.queue[0].word.surface, WORD_SPEED)

    def on_listen_sentence(self) -> None:
        if self.speech is not None and self.queue and self.queue[0].has_sentence:
            self.speech.speak(self.queue[0].sentence, SENTENCE_SPEED)
