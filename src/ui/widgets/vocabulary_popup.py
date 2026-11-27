"""The dictionary card that pops up when the player clicks a word.

Created once by `OverlayWindow` (src/ui/overlay/window.py) as `dictionary_popup`. Clicking an
underlined word in the Dialogue tab, or a row in the Vocabulary tab, calls
`OverlayWindow.on_vocab_click`, which looks the word up and calls `show_entry` with a position
just below the HUD. While the popup is open the HUD counts as "busy" and stays visible.

The card shows: the word, its pinyin, a short meaning, "part of speech · category", a longer
definition, an example sentence, and Listen / Save / Copy buttons. Listen speaks the word with
the local Chinese voice; Save puts the word in the adventurer's journal as a flashcard.
"""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from src.i18n import t
from src.models.dialogue import VocabularyEntry
from src.theme import colors


class DictionaryPopup(QFrame):
    """A frameless popup card describing one `VocabularyEntry`.

    `Qt.WindowType.Popup` makes Qt close it automatically when the user clicks anywhere
    outside it or presses Escape, like a menu.
    """

    # The user pressed "Save vocabulary"; carries the entry's surface form (the word).
    save_requested = pyqtSignal(str)
    # The user pressed "Listen"; carries the word to speak.
    listen_requested = pyqtSignal(str)
    # The popup was hidden, for whatever reason (outside click, Escape, code).
    closed = pyqtSignal()

    def __init__(self, parent=None):
        """Build the (empty, hidden) card once; `show_entry` fills and opens it each time."""
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("dictPopup")
        # Initial card look. It is applied again in `show_entry`, because the accent colour
        # (which HAIRLINE_GOLD follows) may change between one popup and the next.
        self.setStyleSheet(
            f"""
            QFrame#dictPopup {{
                background: {colors.BG_ELEVATED};
                border: 1px solid {colors.HAIRLINE_GOLD};
                border-radius: 10px;
            }}
            """
        )

        # --- text rows, top to bottom ---
        self.word = QLabel()  # the headword, large and in the accent colour
        self.word.setStyleSheet(
            f"color: {colors.ACCENT_GOLD}; font-size: 20px; font-weight: 600;"
        )
        self.pron = QLabel()  # pinyin
        self.pron.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 13px;")
        self.meaning = QLabel()  # short English meaning
        self.meaning.setStyleSheet(f"color: {colors.TEXT_PRIMARY}; font-size: 14px;")
        self.meta = QLabel()  # "part of speech · category"
        self.meta.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
        # Definition and example can be long sentences, so they wrap.
        self.definition = QLabel()
        self.definition.setWordWrap(True)
        self.definition.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")
        self.example = QLabel()
        self.example.setWordWrap(True)
        self.example.setStyleSheet(f"color: {colors.TEXT_SECONDARY}; font-size: 12px;")

        # --- action buttons (same quiet style for both) ---
        self.listen_btn = QPushButton("Listen")
        self.save_btn = QPushButton("Save vocabulary")
        self.copy_btn = QPushButton("Copy")
        for btn in (self.listen_btn, self.save_btn, self.copy_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: {colors.FILL_SUBTLE};
                    border: none;
                    color: {colors.TEXT_PRIMARY};
                    border-radius: 7px;
                    padding: 6px 12px;
                    font-size: 12px;
                }}
                QPushButton:hover {{ background: {colors.FILL_HOVER}; }}
                QPushButton:disabled {{ color: {colors.TEXT_FAINT}; }}
                """
            )

        self.listen_btn.clicked.connect(lambda: self.listen_requested.emit(self.entry_key))
        self.save_btn.clicked.connect(self.on_save)
        self.copy_btn.clicked.connect(self.on_copy)
        self.entry_key = ""  # surface form of the entry currently shown, sent with save_requested

        # Buttons left-aligned; the stretch soaks up the rest of the row.
        actions = QHBoxLayout()
        actions.addWidget(self.listen_btn)
        actions.addWidget(self.save_btn)
        actions.addWidget(self.copy_btn)
        actions.addStretch()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        lay.addWidget(self.word)
        lay.addWidget(self.pron)
        lay.addWidget(self.meaning)
        lay.addWidget(self.meta)
        lay.addWidget(self.definition)
        lay.addWidget(self.example)
        lay.addLayout(actions)
        # Without a minimum, a short word would make a cramped card with wrapped buttons.
        self.setMinimumWidth(220)

    def show_entry(
        self,
        entry: VocabularyEntry,
        global_pos,
        saved: bool = False,
        can_listen: bool = True,
    ) -> None:
        """Fill the card with `entry` and open it with its top-left corner at `global_pos`.

        `global_pos` is in screen coordinates (the HUD passes the point just below itself).
        `saved` says the word is already in the journal, so the button reads "Saved" and does
        nothing. `can_listen` hides the Listen button when no voice is available.
        """
        # Re-apply the accent-dependent styles; see the note in `__init__`.
        self.word.setStyleSheet(
            f"color: {colors.ACCENT_GOLD}; font-size: 20px; font-weight: 600;"
        )
        self.setStyleSheet(
            f"""
            QFrame#dictPopup {{
                background: {colors.BG_ELEVATED};
                border: 1px solid {colors.HAIRLINE_GOLD};
                border-radius: 10px;
            }}
            """
        )
        # Reset the Save button: it may still say "Saved" (disabled) from the previous word.
        # Button texts are translated here so a language change is picked up.
        self.entry_key = entry.surface
        self.save_btn.setText(t("Saved") if saved else t("Save vocabulary"))
        self.save_btn.setEnabled(not saved)
        self.copy_btn.setText(t("Copy"))
        self.listen_btn.setText(t("Listen"))
        self.listen_btn.setVisible(can_listen)

        self.word.setText(entry.surface)
        self.pron.setText(entry.pronunciation or "")
        self.pron.setVisible(bool(entry.pronunciation))
        self.meaning.setText(entry.meaning)
        # Category enum value -> readable, translated label, e.g. "game_term" -> "Game Term".
        cat = t(entry.category.value.replace("_", " ").title())
        pos = entry.part_of_speech or "—"
        self.meta.setText(f"{pos} · {cat}")
        # Optional rows are hidden when empty so the card has no blank gaps.
        self.definition.setText(entry.definition or "")
        self.definition.setVisible(bool(entry.definition))
        if entry.example_sentence:
            self.example.setText(entry.example_sentence)
            self.example.show()
        else:
            self.example.hide()
        # Shrink/grow to fit the new content before showing, so the card is never stale-sized.
        self.adjustSize()
        self.move(global_pos)
        self.show()

    def on_save(self) -> None:
        """Ask the owner to save the word, and show "Saved" so it is not saved twice."""
        self.save_requested.emit(self.entry_key)
        self.save_btn.setText(t("Saved"))
        self.save_btn.setEnabled(False)

    def on_copy(self) -> None:
        """Copy "word<newline>meaning" to the system clipboard."""
        text = f"{self.word.text()}\n{self.meaning.text()}"
        QGuiApplication.clipboard().setText(text)

    def hideEvent(self, event) -> None:
        """Announce every close through `closed`, however it happened."""
        self.closed.emit()
        super().hideEvent(event)
