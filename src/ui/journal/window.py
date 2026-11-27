"""The adventurer's journal window: saved words, every word met so far, and flashcard review.

Opened from the book button in the HUD's header (`OverlayWindow.open_journal`). It is an
ordinary window, not an overlay, and the HUD steps aside while it is open (the same way it
does for Settings).

    Adventurer's Journal                      12 saved · 48 seen · 5 due
    [Saved | All words | Review | History | Phrases]
    search box
    the selected page
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from src.branding import APP_NAME
from src.i18n import language, t
from src.models.settings import AppSettings, SettingsStore
from src.services.journal import Journal
from src.services.speech import Speech
from src.theme.apply import apply_theme
from src.theme.hud_style import hud_stylesheet
from src.theme.settings_style import settings_stylesheet
from src.ui.journal.review_page import ReviewPage
from src.ui.journal.history_page import HistoryPage
from src.ui.journal.phrase_review_page import PhraseReviewPage
from src.ui.journal.words_page import WordsPage
from src.ui.widgets.segmented_tabs import SegmentedTabs

TAB_LABELS = ["Saved", "All words", "Review", "History", "Phrases"]  # English keys; shown through t()
HISTORY_TAB = 3


class JournalWindow(QWidget):
    """Top-level journal window. It owns no data: everything lives in the `Journal`."""

    visibility_changed = pyqtSignal()  # opened or closed: the HUD steps aside while we're open

    def __init__(self, journal: Journal, speech: Speech | None, store: SettingsStore, parent=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setObjectName("settingsRoot")  # the root background rule of settings_stylesheet()
        self.setMinimumSize(560, 520)
        self.resize(640, 680)
        self.journal = journal
        self.store = store
        self.built_language = language()
        self.style_accent = None

        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        self.stats = QLabel()
        self.stats.setObjectName("pageSubtitle")
        header = QHBoxLayout()
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.stats, 0, Qt.AlignmentFlag.AlignBottom)

        self.tabs = SegmentedTabs([t(label) for label in TAB_LABELS])
        self.tabs.changed.connect(self.on_tab)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(t("Search words"))
        self.search.textChanged.connect(self.on_search)

        self.saved_page = WordsPage(journal, speech, saved_only=True)
        self.all_page = WordsPage(journal, speech, saved_only=False)
        self.review_page = ReviewPage(journal, speech)
        self.history_page = HistoryPage(journal)
        self.phrase_review_page = PhraseReviewPage(journal, store, speech)
        self.pages = QStackedWidget()
        for page in (
            self.saved_page,
            self.all_page,
            self.review_page,
            self.history_page,
            self.phrase_review_page,
        ):
            self.pages.addWidget(page)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)
        root.addLayout(header)
        root.addWidget(self.tabs, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(self.search)
        root.addWidget(self.pages, 1)

        # Any change to the journal (a word saved from the HUD, a card graded...) refreshes
        # the lists. Deferred, because the click that caused it may be inside a row that the
        # refresh is about to replace.
        journal.changed.connect(self.on_journal_changed)
        store.subscribe(self.on_store)
        self.retranslate()
        self.on_store(store.current)

    # ----- keeping up to date -----

    def on_store(self, settings: AppSettings) -> None:
        """Theme and language follow the settings, like every other window."""
        apply_theme(settings)
        self.history_page.set_tone_coloring(settings.tone_coloring)
        self.phrase_review_page.show_card()
        if self.style_accent != settings.accent_color:
            self.style_accent = settings.accent_color
            self.setStyleSheet(settings_stylesheet() + hud_stylesheet())
        if language() != self.built_language:
            self.built_language = language()
            QTimer.singleShot(0, self.retranslate)

    def retranslate(self) -> None:
        """Set every piece of text that is fixed (not data) in the current interface language."""
        self.setWindowTitle(f"{APP_NAME} — {t('Journal')}")
        self.title.setText(t("Adventurer's Journal"))
        self.tabs.set_labels([t(label) for label in TAB_LABELS])
        self.search.setPlaceholderText(t("Search dialogue history") if self.pages.currentIndex() == HISTORY_TAB else t("Search words"))
        self.phrase_review_page.retranslate()
        self.refresh()

    def refresh(self) -> None:
        saved, seen, due = self.journal.counts()
        self.stats.setText(f"{saved} {t('saved')} · {seen} {t('seen')} · {due} {t('due')}")
        index = self.pages.currentIndex()
        if index == 0:
            self.saved_page.refresh()
        elif index == 1:
            self.all_page.refresh()
        elif index == 2:
            self.review_page.refresh()
        elif index == HISTORY_TAB:
            self.history_page.refresh()
        elif index == 4:
            self.phrase_review_page.refresh()

    def on_journal_changed(self) -> None:
        # Only the statistics and word lists refresh. The review page keeps its own session,
        # so grading a card does not reshuffle the cards under the player.
        QTimer.singleShot(0, self.refresh)

    def on_tab(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.search.setVisible(index in {0, 1, HISTORY_TAB})
        self.search.setPlaceholderText(t("Search dialogue history") if index == HISTORY_TAB else t("Search words"))
        if index == 0:
            self.saved_page.set_search(self.search.text())
        elif index == 1:
            self.all_page.set_search(self.search.text())
        elif index == 2:
            self.review_page.refresh()
        elif index == HISTORY_TAB:
            self.history_page.set_search(self.search.text())
        elif index == 4:
            self.phrase_review_page.refresh()

    def on_search(self, text: str) -> None:
        index = self.pages.currentIndex()
        if index == 0:
            self.saved_page.set_search(text)
        elif index == 1:
            self.all_page.set_search(text)
        elif index == HISTORY_TAB:
            self.history_page.set_search(text)

    # ----- window events -----

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
        self.visibility_changed.emit()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.visibility_changed.emit()
