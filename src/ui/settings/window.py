"""Settings window: category list, the selected page, and a live preview of the HUD text.

The window is laid out in three columns:

    +-----------+------------------------------+------------------+
    | nav list  | selected SettingsPage        | LIVE PREVIEW     |
    | (170 px)  | (stretches)                  | (330 px)         |
    +-----------+------------------------------+------------------+

How it fits into the app:

* The overlay (`src/ui/overlay/window.py`) creates one `SettingsWindow` lazily, the first time
  the user opens Settings, and reuses it afterwards. It listens to `visibility_changed` so the
  HUD can hide while this window is on screen (the two would otherwise overlap).
* All preferences live in a single shared `SettingsStore` (`src/models/settings.py`). Each page
  writes to that store when a control changes, and this window subscribes to the store so the
  theme, the pages and the preview are refreshed after every change, wherever it came from
  (this window, the HUD's padlock button, dragging the HUD, "Reset all settings", ...).
* Text is translated with `t()` from `src/i18n`. Because `t()` reads the current language at the
  moment a label is created, switching the HUD language means rebuilding every page; see
  `rebuild_for_language`.
"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.branding import APP_NAME
from src.i18n import language, t
from src.models.settings import AppSettings, SettingsStore
from src.services.ocr_dialogue import preview_dialogue
from src.theme.apply import apply_theme
from src.theme.settings_style import settings_stylesheet
from src.ui.settings.pages.about import AboutPage
from src.ui.settings.pages.appearance import AppearancePage
from src.ui.settings.pages.capture import CapturePage
from src.ui.settings.pages.languages import LanguagesPage
from src.ui.settings.pages.learning import LearningPage
from src.ui.settings.pages.overlay import OverlayPage
from src.ui.widgets.annotated_dialogue import AnnotatedDialogue
from src.ui.widgets.speaker_card import SpeakerCard
from src.ui.widgets.translation_panel import TranslationPanel


class SettingsWindow(QWidget):
    """Top-level preferences window with a page per category and a live HUD preview.

    The window owns no settings of its own: it only shows and edits the shared `SettingsStore`.
    `on_reset_position` and `on_quit` are callbacks supplied by the overlay, because only the
    overlay knows how to re-dock the HUD or shut the app down; they are passed through to the
    Overlay page's buttons.
    """

    visibility_changed = pyqtSignal()  # opened or closed: the HUD steps aside while we're open

    def __init__(
        self,
        store: SettingsStore,
        parent=None,
        on_reset_position: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ):
        super().__init__(parent)
        # Even if a parent is given, keep this a separate top-level window (with its own title
        # bar) rather than a child widget painted inside the parent.
        self.setWindowFlag(Qt.WindowType.Window, True)
        # Object name used as the root selector by the settings stylesheet.
        self.setObjectName("settingsRoot")
        # The larger page column keeps the setting cards readable alongside navigation and
        # the live preview, even when labels wrap in another interface language.
        self.setMinimumSize(1000, 620)
        self.resize(1120, 720)
        self.store = store
        # A fixed sample line (Paimon greeting the Traveler) rendered in the preview column, so
        # changes are visible even when the game is not running.
        self.dialogue = preview_dialogue()
        # Set language, accent and dialogue font globally before any widget text is created,
        # so the very first build already uses the saved preferences.
        apply_theme(store.current)

        self.on_reset_position = on_reset_position
        self.on_quit = on_quit
        self.pages: list = []

        # ---- left column: category list ----------------------------------------------------
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setFixedWidth(170)
        self.nav.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.nav.setAccessibleName(t("Settings categories"))

        # ---- middle column: one page per category, only the selected one visible ------------
        self.page_stack = QStackedWidget()
        # Row N in the nav list corresponds to page N in the stack (both are filled in the same
        # order by build_pages), so the row index can drive the stack directly.
        self.nav.currentRowChanged.connect(self.page_stack.setCurrentIndex)
        self.build_pages()
        self.nav.setCurrentRow(0)

        # ---- right column + overall layout --------------------------------------------------
        self.preview = self.build_preview()
        body = QHBoxLayout()
        body.setSpacing(20)
        body.addWidget(self.nav)
        # Stretch factor 1: the page column takes all extra width; nav and preview are fixed.
        body.addWidget(self.page_stack, 1)
        body.addWidget(self.preview)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.addLayout(body)

        # Remember which language the pages were built in, so on_store can tell when the user
        # has switched language and the pages need rebuilding.
        self.built_language = language()
        # Accent the stylesheet was last generated for; None forces the first on_store call to
        # build it.
        self.style_accent = None

        # Paint everything once with the current settings, then follow every later change.
        self.on_store(store.current)
        store.subscribe(self.on_store)

    def build_pages(self) -> None:
        """(Re)create every page; run again when the HUD language changes."""
        self.setWindowTitle(f"{APP_NAME} — {t('Settings')}")
        # Throw away the old pages. deleteLater (rather than immediate deletion) is the safe Qt
        # way to destroy a widget that may still be in the middle of handling an event.
        for page in self.pages:
            self.page_stack.removeWidget(page)
            page.deleteLater()
        self.nav.clear()
        # The order of this list is the order of the categories in the nav list.
        self.pages = [
            OverlayPage(self.store, self.on_reset_position, self.on_quit),
            AppearancePage(self.store),
            LearningPage(self.store),
            LanguagesPage(self.store),
            CapturePage(self.store),
            AboutPage(self.store),
        ]
        # Add each page's (translated) title to the nav list and the page itself to the stack,
        # keeping list rows and stack indexes aligned.
        for page in self.pages:
            QListWidgetItem(t(page.TITLE), self.nav)
            self.page_stack.addWidget(page)

    def rebuild_for_language(self) -> None:
        """Rebuild all translated text after the HUD language changed.

        Keeps the user on the page they were looking at (normally Languages, where the switch
        is made) instead of jumping back to the first one.
        """
        # currentRow() is -1 when nothing is selected; fall back to the first page.
        row = max(self.nav.currentRow(), 0)
        self.build_pages()
        self.nav.setCurrentRow(row)
        # The preview column is not rebuilt, so retranslate its heading by hand.
        self.preview_title.setText(t("LIVE PREVIEW"))
        self.built_language = language()
        # Freshly built pages read the store at construction time, but sync anyway so every
        # control is guaranteed to match the current settings.
        for page in self.pages:
            page.sync(self.store.current)

    def build_preview(self) -> QWidget:
        """Build the right-hand "LIVE PREVIEW" column.

        It uses the same widgets as the real HUD (speaker card, annotated dialogue with pinyin,
        translation panel) so that what the user sees here is exactly what the HUD will show.
        The widgets are kept on `self` so `on_store` can re-render them after each change.
        """
        frame = QWidget()
        # Fixed width so the window's page column alone absorbs resizing.
        frame.setFixedWidth(330)
        title = QLabel(t("LIVE PREVIEW"))
        title.setObjectName("previewTitle")
        # Kept so rebuild_for_language can retranslate it.
        self.preview_title = title

        # The card mimics the HUD panel: speaker, then dialogue, then translation.
        card = QFrame()
        card.setObjectName("previewCard")
        self.preview_speaker = SpeakerCard()
        self.preview_dialogue = AnnotatedDialogue()
        self.preview_translation = TranslationPanel()
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(14, 12, 14, 14)
        card_lay.setSpacing(12)
        card_lay.addWidget(self.preview_speaker)
        card_lay.addWidget(self.preview_dialogue)
        card_lay.addWidget(self.preview_translation)
        # Any spare height goes below the content, so the text stays at the top of the card.
        card_lay.addStretch(1)

        # Column layout: heading above the card, both pinned to the top of the window.
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(card)
        lay.addStretch(1)
        return frame

    def on_store(self, settings: AppSettings) -> None:
        """Store listener: bring the theme, every page and the preview up to date.

        Runs once at start-up and then after every `store.update(...)` / `store.reset()`, no
        matter which part of the app made the change.
        """
        # Push language, accent colour and dialogue font into the global theme state.
        apply_theme(settings)
        # Regenerating the stylesheet restyles every widget in the window, which is costly, so
        # only do it when the accent colour (the one thing it depends on) actually changed.
        if self.style_accent != settings.accent_color:
            self.style_accent = settings.accent_color
            self.setStyleSheet(settings_stylesheet())
        # getattr with a default: on_store can run before built_language is assigned, in which
        # case it compares equal and no rebuild is triggered.
        if language() != getattr(self, "built_language", language()):
            # Deferred: the control that changed the language is inside a page about to be replaced.
            QTimer.singleShot(0, self.rebuild_for_language)
        # Update every control to the new values (e.g. the Lock toggle after the HUD padlock
        # was clicked).
        for page in self.pages:
            page.sync(settings)
        # Re-render the preview with the new fonts, sizes, colours and learning options.
        self.preview_speaker.set_speaker(self.dialogue.speaker)
        self.preview_dialogue.set_dialogue(self.dialogue, settings)
        self.preview_translation.set_dialogue(self.dialogue, settings)

    def showEvent(self, event) -> None:
        """Qt hook: the window appeared; tell the overlay so the HUD can hide."""
        super().showEvent(event)
        self.visibility_changed.emit()

    def hideEvent(self, event) -> None:
        """Qt hook: the window was closed or hidden; tell the overlay so the HUD can return."""
        super().hideEvent(event)
        self.visibility_changed.emit()
