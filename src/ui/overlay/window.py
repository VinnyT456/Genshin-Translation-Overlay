"""The floating HUD window that sits on top of Genshin.

Layout, top to bottom, inside one rounded translucent panel:

    header bar      app name, Dialogue / Vocabulary / Breakdown tabs, journal, settings, lock
    ─────────────   thin rule
    speaker row     speaker card, Listen button, status badge ("Live", "Waiting"...), and
                    OCR / translation language menus
    pages           the current tab: annotated dialogue, vocabulary list, or sentence breakdown
    translation     only under the Dialogue tab, and only for lines that get translated

The window docks to a slot computed from the game window (see GameDock). Its height shrinks
to fit the content, up to the slot's height.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from uuid import uuid4

from PyQt6.QtCore import QPoint, QRectF, QSignalBlocker, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.i18n import t
from src.platforms import configure_overlay, invalidate_shadow
from src.platforms import set_ignores_mouse as native_set_ignores_mouse
from src.models.dialogue import DialogueLine, LearningMode
from src.models.settings import AppSettings, SettingsStore
from src.services import speech as speech_service
from src.capture.languages import get_language
from src.services.ocr_dialogue import dialogue_from_ocr, idle_dialogue, parse_speaker
from src.services.segment import has_hanzi
from src.services.translation import worker as translation_states
from src.theme import colors
from src.theme.apply import apply_theme
from src.theme.hud_style import hud_stylesheet
from src.ui.overlay.hover_fade import HoverFade
from src.ui.widgets.annotated_dialogue import AnnotatedDialogue
from src.ui.widgets.header import OverlayHeader
from src.ui.widgets.hud_pages import BreakdownPage, VocabularyPage, VocabRow
from src.ui.widgets.icon_button import IconButton
from src.ui.widgets.idle_state import IdleState
from src.ui.widgets.language_selector import LanguageSelector
from src.ui.widgets.translation_language_selector import TranslationLanguageSelector
from src.ui.widgets.speaker_card import SpeakerCard
from src.ui.widgets.status_badge import StatusBadge
from src.ui.widgets import translation_panel as panel_states
from src.ui.widgets.translation_panel import TranslationPanel
from src.ui.widgets.vocabulary_popup import DictionaryPopup
from src.ui.widgets.pronunciation_token import SpeakableLabel

# The panel never gets shorter than this (header, speaker row and a single line of text).
MIN_PANEL_HEIGHT = 130
# Default slot size before the HUD has docked to a game window.
DEFAULT_SLOT = (580, 286)

# Fixed vertical sizes in the panel, in points (used to work out how tall the HUD must be).
HEADER_HEIGHT = 30
GAP_UNDER_HEADER = 8
RULE_HEIGHT = 1
GAP_UNDER_RULE = 10
GAP_UNDER_SPEAKER_ROW = 8
GAP_BELOW_PAGES = 8  # space above the rule that separates the translation from the original
GAP_ABOVE_TRANSLATION = 8  # space under that rule, before the original text
PAGE_PADDING = 4  # a little room so the last line of a page is never clipped

# A press-and-release that moves less than this many points is a click, not a drag.
DRAG_THRESHOLD = 8

# Learning modes that hide the translation (main line) until the player reveals it.
HIDDEN_TRANSLATION_MODES = (LearningMode.IMMERSION, LearningMode.CHALLENGE)

# Capture state (from CaptureService) -> status badge shown in the HUD.
BADGE_FOR_CAPTURE_STATE = {
    "": "waiting",
    "starting": "waiting",
    "stalled": "stalled",
    "no_permission": "blocked",
    "no_backend": "capture_unavailable",
}


def bring_to_front(window: QWidget) -> None:
    """Show a separate window (settings, journal) and make it the active one."""
    window.show()
    window.raise_()
    window.activateWindow()


def scroll_area(widget: QWidget) -> QScrollArea:
    """Wrap a page so long content scrolls vertically instead of growing the HUD forever."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


class HudPanel(QFrame):
    """The rounded translucent card behind everything.

    Painted by hand instead of with a stylesheet: opacity and corner radius change live while
    their sliders are dragged, and re-applying a stylesheet on every tick is far too slow.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mainPanel")
        self.fill_alpha = 204  # 0..255
        self.corner_radius = 14
        self.border_color = QColor(217, 185, 122, 77)

    def set_look(self, opacity: float, radius: int, border: QColor) -> None:
        alpha = max(0, min(255, int(opacity * 255)))
        look = (alpha, radius, border)
        if look != (self.fill_alpha, self.corner_radius, self.border_color):
            self.fill_alpha, self.corner_radius, self.border_color = look
            self.update()  # schedule a repaint

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Inset by half a pixel so the 1px border lands exactly on pixels (crisp, not blurry).
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(20, 26, 38, self.fill_alpha))
        painter.setPen(QPen(self.border_color, 1))
        painter.drawRoundedRect(rect, self.corner_radius, self.corner_radius)


class OverlayWindow(QWidget):
    """The HUD. See the module docstring for its layout."""

    def __init__(
        self,
        dialogue: DialogueLine,
        dictionary,  # anything with .lookup(key) -> VocabularyEntry | None
        settings_store: SettingsStore,
        parent=None,
        journal=None,  # services.journal.Journal: saved words and flashcards; None = no journal
        speech=None,  # services.speech.Speech: local language-matched voice; None = no Listen buttons
    ):
        super().__init__(parent)
        self.dialogue = dialogue  # the line currently on screen
        self.dictionary = dictionary
        self.settings_store = settings_store
        self.journal = journal
        self.speech = speech
        self.popup_entry = None  # the dictionary entry the popup is showing, for "Save vocabulary"
        self.translator = None  # services.translation.worker.TranslationWorker; None = no translation
        self.translation_id: int | None = None  # the request whose result the HUD is waiting for
        self.translation_source: tuple[str, str] | None = None  # (line, speaker) sent with translation_id
        self.translated: tuple[str, ...] | None = None  # (line, name) translations on screen

        # A frameless, always-on-top tool window that never takes focus away from the game.
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        # --- state ---
        self.slot_width, self.slot_height = DEFAULT_SLOT  # the dock slot; height is a maximum
        self.dock_rect = None  # last slot from GameDock, to re-dock after a reset
        self.drag_offset: QPoint | None = None  # cursor position inside the window while dragging
        self.drag_start: QPoint | None = None  # where the press happened, to tell clicks from drags
        self.ignores_mouse = False  # click-through currently applied
        self.game_visible = True  # GameDock says the game is in front
        self.live = None  # LiveDialogue when driven by capture; None in --demo
        self.capture_state = ""
        self.ocr_ready = True  # False while capture is warming the recognition model
        self.ocr_progress = 100
        self.dialogue_visible = False  # capture sees a speaker and a line right now
        self.last_ocr: tuple[str, str] | None = None  # (speaker, line) behind self.dialogue
        self.history_entry_id: str | None = None  # one entry follows OCR growth until the next line
        self.last_mode = settings_store.current.learning_mode
        self.last_language = settings_store.current.source_language
        # What decides whether (and how) a line is translated, to notice when it changes.
        self.last_translation_options = self.translation_options(settings_store.current)
        self.panel_accent = None  # accent colour the panel stylesheet was built for
        self.settings_window = None  # created on first open
        self.journal_window = None  # created on first open

        self.build_layout()
        self.apply_size(self.slot_width, self.slot_height)
        self.connect_signals()

        # Fades the HUD out while the cursor is over it, and handles click-through.
        self.fade = HoverFade(
            self,
            is_busy=self.is_busy,
            hidden_opacity=lambda: self.settings_store.current.hover_opacity / 100,
        )
        # Immersion / Challenge: reveals the selected translation after a delay.
        self.reveal_timer = QTimer(self)
        self.reveal_timer.setSingleShot(True)
        self.reveal_timer.timeout.connect(self.reveal_translation)
        # Auto-play waits until OCR stops updating (typewriter / progressive reads), then speaks.
        self.autoplay_timer = QTimer(self)
        self.autoplay_timer.setSingleShot(True)
        self.autoplay_timer.timeout.connect(self.autoplay_line)
        # Do not run Marian on every typewriter tick — wait until OCR settles (like auto-play).
        self.translate_timer = QTimer(self)
        self.translate_timer.setSingleShot(True)
        self.translate_timer.timeout.connect(self.request_translation)

        settings_store.subscribe(self.on_settings_changed)
        self.refresh_all(settings_store.current)
        self.fade.start()

    # ------------------------------------------------------------------ building

    def build_layout(self) -> None:
        self.panel_frame = HudPanel(self)

        self.header_bar = OverlayHeader()
        rule = QFrame()
        rule.setObjectName("hudRule")
        rule.setFixedHeight(RULE_HEIGHT)

        # Speaker row: [speaker card][waiting banner][stretch][listen][badge][OCR][translation][mode].
        # The card and the banner never show together: the card while someone is speaking, the
        # banner ("✦ Waiting for dialogue…") while nobody is. The stretch at index 2 takes the
        # slack while the card is hidden, keeping the controls right-aligned.
        self.speaker_card = SpeakerCard()
        self.idle_state = IdleState()  # shown instead of the line while nothing is on screen
        self.status_badge = StatusBadge()
        self.language_selector = LanguageSelector()
        self.translation_language_selector = TranslationLanguageSelector()
        self.ocr_language_tag = QLabel("OCR")
        self.ocr_language_tag.setStyleSheet(
            f"color: {colors.TEXT_FAINT}; font-size: 10px; font-weight: 600;"
        )
        self.translation_language_tag = QLabel("→")
        self.translation_language_tag.setToolTip(t("Translation language"))
        self.translation_language_tag.setStyleSheet(
            f"color: {colors.TEXT_FAINT}; font-size: 12px; font-weight: 600;"
        )
        # Speaks the line on screen. Checked (and showing a cross) while something is playing.
        self.listen_btn = IconButton("volume-2", t("Listen"), checked_icon="x")
        self.listen_btn.setCheckable(True)
        self.speaker_row = QHBoxLayout()
        self.speaker_row.setContentsMargins(0, 0, 0, 0)
        self.speaker_row.setSpacing(12)
        self.speaker_row.addWidget(self.speaker_card, 1)
        self.speaker_row.addWidget(self.idle_state.banner, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speaker_row.addStretch(0)
        self.speaker_row.addWidget(self.listen_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speaker_row.addWidget(self.status_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speaker_row.addWidget(self.ocr_language_tag, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speaker_row.addWidget(self.language_selector, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speaker_row.addWidget(self.translation_language_tag, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speaker_row.addWidget(self.translation_language_selector, 0, Qt.AlignmentFlag.AlignVCenter)

        # The three tab pages.
        self.annotated = AnnotatedDialogue()  # the line with pinyin over each word
        dialogue_page = QWidget()
        dialogue_layout = QVBoxLayout(dialogue_page)
        dialogue_layout.setContentsMargins(0, 0, 0, 0)
        dialogue_layout.setSpacing(0)
        dialogue_layout.addWidget(self.idle_state)
        dialogue_layout.addWidget(self.annotated)
        dialogue_layout.addStretch(1)
        self.vocab = VocabularyPage()
        self.breakdown = BreakdownPage()
        self.page_widgets = (dialogue_page, self.vocab, self.breakdown)
        self.pages = QStackedWidget()
        for page in self.page_widgets:
            self.pages.addWidget(scroll_area(page))

        self.translation = TranslationPanel()
        self.row_gap = QWidget()  # space under the speaker row; not needed while nothing is below
        self.row_gap.setFixedHeight(GAP_UNDER_SPEAKER_ROW)
        self.translation_rule = QFrame()
        self.translation_rule.setObjectName("hudRule")
        self.translation_rule.setFixedHeight(1)
        self.translation_top = QWidget()  # space above the rule
        self.translation_top.setFixedHeight(GAP_BELOW_PAGES)
        self.translation_gap = QWidget()
        self.translation_gap.setFixedHeight(GAP_ABOVE_TRANSLATION)

        self.panel_layout = QVBoxLayout(self.panel_frame)
        self.panel_layout.setContentsMargins(14, 10, 12, 12)
        self.panel_layout.setSpacing(0)
        self.panel_layout.addWidget(self.header_bar)
        self.panel_layout.addSpacing(GAP_UNDER_HEADER)
        self.panel_layout.addWidget(rule)
        self.panel_layout.addSpacing(GAP_UNDER_RULE)
        self.panel_layout.addLayout(self.speaker_row)
        self.panel_layout.addWidget(self.row_gap)
        self.panel_layout.addWidget(self.pages)
        self.panel_layout.addWidget(self.translation_top)
        self.panel_layout.addWidget(self.translation_rule)
        self.panel_layout.addWidget(self.translation_gap)
        self.panel_layout.addWidget(self.translation)
        self.panel_layout.addStretch(1)  # the "tail": absorbs spare height (see fit_height)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.panel_frame)

        self.dictionary_popup = DictionaryPopup()

    def connect_signals(self) -> None:
        # The header and speaker card are drag handles (see eventFilter).
        self.header_bar.installEventFilter(self)
        self.speaker_card.installEventFilter(self)

        self.header_bar.settings_clicked.connect(self.open_settings)
        self.header_bar.journal_clicked.connect(self.open_journal)
        self.header_bar.journal_btn.setVisible(self.journal is not None)
        self.header_bar.lock_toggled.connect(lambda locked: self.settings_store.update(locked=locked))
        self.header_bar.tab_changed.connect(self.on_tab)
        self.language_selector.language_changed.connect(
            lambda code: self.settings_store.update(source_language=code)
        )
        self.translation_language_selector.language_changed.connect(
            lambda code: self.settings_store.update(translation_target_language=code)
        )
        self.annotated.vocab_clicked.connect(self.on_vocab_click)
        self.annotated.word_listen_requested.connect(self.on_listen_word)
        self.vocab.vocab_clicked.connect(lambda key: self.on_vocab_click(key, None))
        self.vocab.word_listen_requested.connect(self.on_listen_word)
        self.breakdown.vocab_clicked.connect(lambda key: self.on_vocab_click(key, None))
        self.breakdown.word_listen_requested.connect(self.on_listen_word)
        self.dictionary_popup.save_requested.connect(self.on_save_word)
        self.dictionary_popup.listen_requested.connect(self.on_listen_word)
        self.listen_btn.clicked.connect(self.on_listen_clicked)
        if self.speech is not None:
            # Bound method (not a lambda) so Qt delivers it on the main thread: the voice
            # reports from its own thread.
            self.speech.state_changed.connect(self.on_speech_state)
        self.translation.reveal_requested.connect(self.reveal_translation)

    # ------------------------------------------------------------------ live dialogue

    def attach_live(self, live) -> None:
        """Drive the HUD from capture: `live` turns OCR text into an annotated line."""
        self.live = live
        live.resources_changed.connect(self.rebuild_live)

    def attach_translation(self, translator) -> None:
        """Translate each live line with `translator` (a `TranslationWorker`).

        The original line is always shown first. The translation arrives a moment later from
        the worker's thread and is filled in only if it still belongs to the line on screen.
        """
        self.translator = translator
        translator.set_beam_size(self.settings_store.current.translation_beam_size)
        translator.result.connect(self.on_translation_result)
        translator.status.connect(self.on_translation_status)
        # Do not load the model here: that competes with the first paint and OCR load.
        # `request_translation` / a deferred kickoff starts it once the HUD is up.

    def show_live_dialogue(self, speaker: str, line: str) -> None:
        """Progressive OCR update: show the growing line, but do not translate yet."""
        if self.last_ocr is not None and self.history_entry_id is not None:
            old_speaker, old_line = self.last_ocr
            if not self.same_growing_dialogue(old_speaker, old_line, speaker, line):
                self.history_entry_id = None
        self.last_ocr = (speaker, line)
        self.stop_speaking()  # the old line is gone; do not keep reading it out
        self.dialogue = self.live.build(speaker, line)
        if self.settings_store.current.learning_mode in HIDDEN_TRANSLATION_MODES:
            self.translation.reset_reveal()  # a new line starts with its translation hidden
        # Mid-typewriter: drop any in-flight translation of a partial line.
        self.translate_timer.stop()
        self.translated = None
        self.translation_id = None
        self.translation_source = None
        if self.translator is not None:
            self.translator.invalidate()
        if self.translation_applies(self.dialogue):
            self.translation.set_status("")
        self.refresh_all(self.settings_store.current)
        self.schedule_autoplay()

    def translate_settled_dialogue(self, speaker: str, line: str) -> None:
        """OCR settled on a finished line — update the HUD if needed, then translate.

        A typewriter pause (end of a sentence, a comma) looks like "finished" to the capture
        worker, so translating right away could translate half a line. Instead wait
        `TRANSLATE_VERIFY_MS`; any new OCR text in that time (`show_live_dialogue`) stops the
        timer, and the line is translated only once it has stayed unchanged for the whole wait.
        """
        if self.last_ocr != (speaker, line):
            # Settle read found a longer/different line than the last progressive peek.
            self.show_live_dialogue(speaker, line)
        self.record_settled_dialogue(speaker, line)
        if self.TRANSLATE_VERIFY_MS <= 0:
            self.request_translation()
        else:
            self.translate_timer.start(self.TRANSLATE_VERIFY_MS)

    def set_dialogue_visible(self, visible: bool) -> None:
        """Capture found (or lost) a speaker and a line on screen. Without both, show nothing."""
        self.dialogue_visible = visible
        if not visible:
            self.clear_live_dialogue()
        self.refresh_status(self.settings_store.current)

    def clear_live_dialogue(self) -> None:
        if self.last_ocr is None:
            self.history_entry_id = None
            return  # already empty
        self.last_ocr = None
        self.history_entry_id = None
        self.autoplay_timer.stop()
        self.translate_timer.stop()
        self.stop_speaking()
        self.cancel_translation()
        self.dialogue = idle_dialogue()
        self.refresh_all(self.settings_store.current)

    def rebuild_live(self) -> None:
        """The dictionary finished loading: redo the current line so it gains meanings."""
        if self.last_ocr is not None:
            self.dialogue = self.with_translation(self.live.build(*self.last_ocr))
            self.refresh_all(self.settings_store.current)

    def set_capture_state(self, state: str) -> None:
        self.capture_state = state
        self.refresh_status(self.settings_store.current)
        # The waiting card changes its text (and may gain a second line) with the state.
        if self.is_idle():
            self.fit_height()

    def set_ocr_ready(self, ready: bool) -> None:
        """Capture finished (or started) loading the text-recognition model."""
        self.ocr_ready = ready
        self.ocr_progress = 100 if ready else 0
        self.refresh_all(self.settings_store.current)

    def set_ocr_progress(self, progress: int) -> None:
        """Update the small loading indicator in the HUD without opening a terminal."""
        self.ocr_progress = progress
        self.refresh_status(self.settings_store.current)

    def refresh_status(self, settings: AppSettings) -> None:
        """Pick the status badge from capture + OCR readiness and whether dialogue is on screen."""
        if self.live is None:
            badge = "demo"
        elif self.ocr_progress < 0:
            badge = "ocr_error"
        elif not self.ocr_ready:
            badge = "loading_ocr"
        elif self.capture_state == "live":
            badge = "live" if self.dialogue_visible else "waiting"
        else:
            badge = BADGE_FOR_CAPTURE_STATE.get(self.capture_state, "offline")
        self.status_badge.set_state(badge)
        if badge == "loading_ocr":
            self.status_badge.set_ocr_progress(self.ocr_progress)
        # While empty, the waiting card explains the same state in words.
        self.idle_state.set_state(badge)

    # ------------------------------------------------------------------ refreshing

    def on_settings_changed(self, settings: AppSettings) -> None:
        if settings.source_language != self.last_language:
            # The line on screen was read in the old language; drop it. Capture starts
            # reading again with the new language's OCR model.
            self.last_language = settings.source_language
            self.clear_live_dialogue()
        if self.translator is not None:
            self.translator.set_beam_size(settings.translation_beam_size)
        options = self.translation_options(settings)
        if options != self.last_translation_options:
            self.last_translation_options = options
            self.on_translation_options_changed(settings)
        if settings.learning_mode != self.last_mode:
            self.last_mode = settings.learning_mode
            if settings.learning_mode in HIDDEN_TRANSLATION_MODES:
                self.translation.reset_reveal()
        self.refresh_all(settings)

    def refresh_all(self, settings: AppSettings) -> None:
        """Push the current settings and dialogue into every part of the HUD."""
        apply_theme(settings)
        self.style_panel(settings)
        self.header_bar.apply_settings(settings)

        # Update both menus without them echoing a "changed" signal back into the settings.
        with QSignalBlocker(self.language_selector):
            self.language_selector.retranslate()
            self.language_selector.set_language(settings.source_language)
        with QSignalBlocker(self.translation_language_selector):
            self.translation_language_selector.retranslate()
            self.translation_language_selector.set_language(settings.translation_target_language)

        display = self.line_for_display()
        self.speaker_card.set_speaker(display.speaker)
        show_speaker = settings.show_speaker and bool(
            display.speaker.name_localized or display.speaker.name_original
        )
        self.speaker_card.setVisible(show_speaker)
        # Keep OCR loading/failure visible even if the optional live-status badge is hidden.
        show_badge = not self.ocr_ready or (settings.show_status_badge and not self.is_idle())
        self.status_badge.setVisible(show_badge)
        # Give the slack to the speaker card when it is shown, otherwise to the stretch.
        self.speaker_row.setStretch(0, 1 if show_speaker else 0)
        self.speaker_row.setStretch(2, 0 if show_speaker else 1)

        self.annotated.set_dialogue(display, settings)
        self.translation.set_dialogue(display, settings)
        # Vocab / breakdown need the Chinese line (with words), not the OCR language.
        study_line = self.line_for_learning(display)
        self.vocab.set_dialogue(study_line, show_details=settings.vocabulary_show_details)
        self.breakdown.set_dialogue(
            study_line,
            show_details=settings.vocabulary_show_details,
            show_grammar=settings.show_grammar_notes,
        )

        self.refresh_status(settings)
        self.update_dialogue_blocks()
        self.fit_height()
        self.fade.set_enabled(settings.hide_on_hover)
        self.fade.refresh()
        self.arm_auto_reveal(settings)

    def style_panel(self, settings: AppSettings) -> None:
        """Opacity and radius are painted (cheap). The stylesheet is only rebuilt when the
        accent colour changes, because that is slow."""
        border = QColor(colors.ACCENT_GOLD)
        border.setAlpha(77)
        self.panel_frame.set_look(settings.background_opacity, settings.corner_radius, border)
        self.ocr_language_tag.setToolTip(t("Game language"))
        self.ocr_language_tag.setStyleSheet(
            f"color: {colors.TEXT_FAINT}; font-size: 10px; font-weight: 600;"
        )
        self.translation_language_tag.setToolTip(t("Translation language"))
        self.translation_language_tag.setStyleSheet(
            f"color: {colors.TEXT_FAINT}; font-size: 12px; font-weight: 600;"
        )
        if self.panel_accent != colors.ACCENT_GOLD:
            self.panel_accent = colors.ACCENT_GOLD
            self.panel_frame.setStyleSheet(hud_stylesheet())

    def arm_auto_reveal(self, settings: AppSettings) -> None:
        """Immersion / Challenge: reveal the selected translation after N seconds (0 = never)."""
        self.reveal_timer.stop()
        if self.translation_is_concealed(settings) and settings.auto_reveal_seconds > 0:
            self.reveal_timer.start(settings.auto_reveal_seconds * 1000)

    def translation_is_concealed(self, settings: AppSettings | None = None) -> bool:
        """True while Immersion/Challenge (or show_translation off) hides the translated main line."""
        settings = settings or self.settings_store.current
        hide = settings.learning_mode in HIDDEN_TRANSLATION_MODES or not settings.show_translation
        # Only conceal once there is a translation to hide; the original stays visible.
        return hide and bool(self.dialogue.translation_natural) and not self.translation.is_revealed

    def reveal_translation(self) -> None:
        """Show the translated main line again (button click or auto-reveal timer)."""
        self.translation.reveal()
        self.update_dialogue_blocks()
        self.fit_height()

    def on_tab(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.update_dialogue_blocks()
        self.fit_height()

    def translation_shown(self) -> bool:
        """Is the translation section on screen? Dialogue tab, a line shown, and a reason for it."""
        has_reason = bool(self.dialogue.translation_natural) or self.translation_applies(self.dialogue)
        return self.pages.currentIndex() == 0 and not self.is_idle() and has_reason

    def is_idle(self) -> bool:
        """True while no dialogue is on screen (the current line is empty)."""
        return not self.dialogue.full_original

    def something_below_row(self) -> bool:
        """Is there anything under the speaker row? Not while simply waiting: just the row."""
        return self.pages.currentIndex() != 0 or not self.is_idle() or not self.idle_state.hint.isHidden()

    def update_dialogue_blocks(self) -> None:
        """Show either the waiting card or the line + translation, and only on the Dialogue tab."""
        idle = self.is_idle()
        self.idle_state.setVisible(idle)
        # Immersion / Challenge: hide the translated main line until the player reveals it.
        conceal = self.translation_is_concealed()
        self.annotated.setVisible(not idle and not conceal)
        # Listen reads the selected translation when available; otherwise the OCR line.
        listen_language = self.speech_language()
        can_listen = self.speech is not None and speech_service.supports_language(listen_language)
        self.listen_btn.setVisible(can_listen and not idle and not conceal)
        show_translation = self.translation_shown()
        self.translation.setVisible(show_translation)
        self.translation_top.setVisible(show_translation)
        self.translation_rule.setVisible(show_translation)
        self.translation_gap.setVisible(show_translation)
        if show_translation:
            self.translation.set_translation_concealed(conceal)

    # ------------------------------------------------------------------ sizing

    def apply_size(self, width: int, height: int) -> None:
        """Set the dock slot. `height` is a maximum: the panel shrinks to its content."""
        self.slot_width, self.slot_height = width, height
        self.fit_height()

    def fit_height(self) -> None:
        """Make the window exactly as tall as its content, between MIN_PANEL_HEIGHT and the slot."""
        width, max_height = self.slot_width, self.slot_height
        # A page of text keeps a sensible minimum. While just waiting there is no text, so the
        # HUD shrinks to its header and controls.
        self.row_gap.setVisible(self.something_below_row())
        waiting = not self.something_below_row()
        min_height = 0 if waiting else min(MIN_PANEL_HEIGHT, max_height)
        margins = self.panel_layout.contentsMargins()
        inner_width = width - margins.left() - margins.right()

        # How tall the current page wants to be at this width, plus anything below it.
        index = self.pages.currentIndex()
        below_pages = 0
        if index == 0 and self.is_idle():
            # Waiting: only the problem hint (if any) is shown under the speaker row.
            hint_height = self.idle_state.height_for(inner_width)
            content_height = hint_height + PAGE_PADDING if hint_height else 0
        elif index == 0:
            content_height = self.annotated.height_for(inner_width) + PAGE_PADDING
            if self.translation_shown():
                translation_layout = self.translation.layout()
                translation_height = max(
                    translation_layout.heightForWidth(inner_width),
                    translation_layout.sizeHint().height(),
                )
                below_pages = (
                    GAP_BELOW_PAGES + 1 + GAP_ABOVE_TRANSLATION + translation_height
                )  # 1 = the hairline rule
        else:
            page = self.page_widgets[index]
            page_layout = page.layout()
            content_height = -1
            if page_layout.hasHeightForWidth():
                content_height = page_layout.heightForWidth(inner_width)
            if content_height < 0:
                content_height = page.sizeHint().height()
            content_height += PAGE_PADDING

        wanted = self.chrome_height() + content_height + below_pages
        height = max(min_height, min(max_height, wanted))

        pages_index = self.panel_layout.indexOf(self.pages)
        tail_index = self.panel_layout.count() - 1
        if wanted > max_height:
            # Too much content: let the pages take all spare room and scroll.
            self.pages.setMinimumHeight(40)
            self.pages.setMaximumHeight(16777215)  # Qt's "no maximum"
            self.panel_layout.setStretch(pages_index, 1)
            self.panel_layout.setStretch(tail_index, 0)
        else:
            # It fits: pages get exactly their height, the tail takes any leftover.
            self.pages.setFixedHeight(content_height)
            self.panel_layout.setStretch(pages_index, 0)
            self.panel_layout.setStretch(tail_index, 1)
        self.setFixedSize(width, height)
        if wanted <= max_height:
            self.trim_slack(min_height)

    def trim_slack(self, min_height: int) -> None:
        """The estimate above can overshoot; measure the real layout and cut empty space."""
        self.layout().activate()
        self.panel_layout.activate()
        last_block = self.translation if self.translation.isVisibleTo(self) else self.pages
        content_bottom = last_block.geometry().bottom() + 1
        slack = self.panel_frame.height() - self.panel_layout.contentsMargins().bottom() - content_bottom
        if slack > 0:
            self.setFixedSize(self.width(), max(min_height, self.panel_frame.height() - slack))

    def chrome_height(self) -> int:
        """Height of everything except the page and translation: margins, header, rule, speaker row."""
        margins = self.panel_layout.contentsMargins()
        row_height = self.language_selector.sizeHint().height()
        if self.speaker_card.isVisibleTo(self):
            row_height = max(row_height, self.speaker_card.sizeHint().height())
        return (
            margins.top()
            + HEADER_HEIGHT
            + GAP_UNDER_HEADER
            + RULE_HEIGHT
            + GAP_UNDER_RULE
            + row_height
            + (GAP_UNDER_SPEAKER_ROW if self.something_below_row() else 0)
            + margins.bottom()
        )

    # ------------------------------------------------------------------ docking & visibility

    def apply_dock(self, hud_rect) -> None:
        """Move into the game's dock slot, shifted by wherever the user dragged the HUD."""
        if hud_rect.isNull() or self.drag_offset is not None:
            return  # never fight the user mid-drag
        self.dock_rect = hud_rect
        if (hud_rect.width(), hud_rect.height()) != (self.slot_width, self.slot_height):
            self.apply_size(hud_rect.width(), hud_rect.height())
        settings = self.settings_store.current
        self.move(hud_rect.x() + settings.dock_offset_x, hud_rect.y() + settings.dock_offset_y)

    def reset_dock_offset(self) -> None:
        """Settings > Overlay > Reset position: forget the drag offset and snap back."""
        self.settings_store.update(dock_offset_x=0, dock_offset_y=0)
        if self.dock_rect is not None:
            self.apply_dock(self.dock_rect)

    def set_game_visible(self, visible: bool) -> None:
        """GameDock: the game is (or is not) in front."""
        self.game_visible = visible
        if not visible:
            # The dictionary popup is a separate window; do not leave it floating on its own.
            self.dictionary_popup.hide()
        self.refresh_visibility()

    def refresh_visibility(self) -> None:
        # Only while the game is in front (GameDock also counts our own app as "in front"
        # while you click the HUD). Always hidden while Settings or the journal is open so they
        # do not overlap.
        shown = self.game_visible and not self.settings_is_open() and not self.journal_is_open()
        self.fade.set_game_visible(shown)

    def is_busy(self) -> bool:
        menu_open = any(
            combo.view().isVisible()
            for combo in (self.language_selector, self.translation_language_selector)
        )
        return self.dictionary_popup.isVisible() or menu_open or self.drag_offset is not None

    def settings_is_open(self) -> bool:
        return self.settings_window is not None and self.settings_window.isVisible()

    def journal_is_open(self) -> bool:
        return self.journal_window is not None and self.journal_window.isVisible()

    # ------------------------------------------------------------------ mouse

    def scrolling_page(self) -> QScrollArea | None:
        """The current page's scroll area, but only while its content really overflows."""
        area = self.pages.currentWidget()
        if area is not None and area.isVisible() and area.verticalScrollBar().maximum() > 0:
            return area
        return None

    def is_button_at(self, global_pos) -> bool:
        """Is the cursor on something you can press? Only these take clicks; the rest of the
        HUD is click-through, so a click there reaches the game underneath.

        That is the tabs, the icon buttons, both language chips, Listen, "Show
        translation", the scrollbar, and the star and name (a small grip to drag the HUD by;
        anywhere else, hold ⌥ to drag).
        """
        header = self.header_bar
        parts = [
            header.mark,
            header.title_label,
            header.tab_bar,
            header.journal_btn,
            header.settings_btn,
            header.lock_btn,
            self.language_selector,
            self.translation_language_selector,
            self.listen_btn,
            self.translation.reveal_btn,
        ]
        # Word lookup and pinyin playback are interactive too. These are added explicitly
        # because click-through mode otherwise lets their clicks reach the game underneath.
        if self.settings_store.current.show_pronunciation:
            parts.extend(token.pron for token in self.annotated.tokens)
        parts.extend(token for token in self.annotated.tokens if token.token.vocab_key)
        if self.pages.currentIndex() in (1, 2):
            study_page = self.page_widgets[self.pages.currentIndex()]
            for row in study_page.findChildren(VocabRow):
                if row.entry_key:
                    parts.append(row)
            parts.extend(study_page.findChildren(SpeakableLabel))
        page = self.scrolling_page()
        if page is not None:
            parts.append(page.verticalScrollBar())
        for part in parts:
            if not part.isVisible():
                continue
            # A few extra pixels around small icons make them easier to hit.
            if part.rect().adjusted(-3, -3, 3, 3).contains(part.mapFromGlobal(global_pos)):
                return True
        return False

    def is_handle_at(self, global_pos) -> bool:
        """Parts that stay visible (do not fade) under hide-on-hover.

        The whole control strip (title bar and speaker row, including the gaps between the
        buttons, so the HUD does not flicker while the mouse crosses from one chip to the
        next), the translation's reveal button, and a page that has a scrollbar. Otherwise
        the HUD would fade out the moment you reached for a control. Visible is not the same
        as clickable: see `is_button_at`.
        """
        # The control strip: from the top of the title bar to the bottom of the speaker row.
        strip = self.panel_frame.rect()
        strip.setBottom(self.speaker_row.geometry().bottom())
        if strip.contains(self.panel_frame.mapFromGlobal(global_pos)):
            return True

        # Controls below the strip that are not always there.
        for part in (self.translation.reveal_btn, self.scrolling_page()):
            if part is not None and part.isVisible() and part.rect().contains(part.mapFromGlobal(global_pos)):
                return True
        return False

    def click_through_setting(self) -> bool:
        return self.settings_store.current.click_through

    def set_ignores_mouse(self, ignore: bool) -> None:
        """Click-through: let mouse clicks fall through to the game underneath."""
        if ignore == self.ignores_mouse:
            return
        self.ignores_mouse = ignore
        if not self.isVisible():
            return  # applied in showEvent once the native window exists
        if not native_set_ignores_mouse(self, ignore):
            # If the platform has no native click-through API, use Qt's input-transparent flag.
            self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, ignore)
            self.show()

    def eventFilter(self, watched, event) -> bool:
        """Drag the HUD by its header or speaker card, and remember where it was dropped."""
        if watched not in (self.header_bar, self.speaker_card):
            return super().eventFilter(watched, event)

        locked = self.settings_store.current.locked
        kind = event.type()
        if kind == event.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = event.globalPosition().toPoint()
            self.drag_offset = self.drag_start - self.frameGeometry().topLeft()
        elif (
            kind == event.Type.MouseMove
            and self.drag_offset is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and not locked
        ):
            self.move(event.globalPosition().toPoint() - self.drag_offset)
        elif kind == event.Type.MouseButtonRelease:
            dragged = False
            if self.drag_start is not None:
                distance = (event.globalPosition().toPoint() - self.drag_start).manhattanLength()
                dragged = distance > DRAG_THRESHOLD and not locked
            self.drag_offset = None
            self.drag_start = None
            if dragged and self.dock_rect is not None:
                # Save the offset from the dock slot, so the HUD keeps it as the game moves.
                self.settings_store.update(
                    dock_offset_x=self.x() - self.dock_rect.x(),
                    dock_offset_y=self.y() - self.dock_rect.y(),
                )
        return super().eventFilter(watched, event)

    # ------------------------------------------------------------------ native window events

    def showEvent(self, event) -> None:
        super().showEvent(event)
        configure_overlay(self)  # apply native overlay behavior for the current platform
        if self.ignores_mouse:
            native_set_ignores_mouse(self, True)
        QTimer.singleShot(0, lambda: invalidate_shadow(self))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # The native shadow follows the window's outline; retrace it after the size changes.
        QTimer.singleShot(0, lambda: invalidate_shadow(self))

    # ------------------------------------------------------------------ popups & settings

    def on_vocab_click(self, key: str, token) -> None:
        """Open the dictionary card for a clicked word."""
        entry = self.dictionary.lookup(key)
        if entry:
            self.popup_entry = entry
            saved = self.journal is not None and self.journal.is_saved(entry.surface)
            self.dictionary_popup.show_entry(
                entry,
                self.mapToGlobal(QPoint(0, self.height())),
                saved=saved,
                can_listen=self.speech is not None,
            )

    def on_save_word(self, surface: str) -> None:
        """"Save vocabulary" in the dictionary card: the word becomes a flashcard."""
        entry = self.popup_entry
        if self.journal is not None and entry is not None and entry.surface == surface:
            # The line on screen is where the word was met, so it becomes the card's sentence.
            self.journal.save_word(entry, sentence=self.dialogue.full_original)

    # ------------------------------------------------------------------ translation

    @staticmethod
    def translation_options(settings: AppSettings) -> tuple:
        """The settings that change what a line's translation is (or whether it has one)."""
        return (
            settings.translation_enabled,
            settings.translation_target_language,
            settings.translation_traditional,
            settings.translation_backend,
            settings.llama_model_path,
        )

    def translation_applies(self, line: DialogueLine) -> bool:
        """Does the selected target differ from the language of this line?"""
        settings = self.settings_store.current
        if self.translator is None or not settings.translation_enabled:
            return False
        source = get_language(line.language)
        target = get_language(settings.translation_target_language)
        if source.chinese and target.chinese:
            target_is_traditional = settings.translation_traditional or target.code == "zh-Hant"
            source_is_traditional = source.code == "zh-Hant"
            return source_is_traditional != target_is_traditional
        return source.code != target.code

    def ensure_translator_started(self) -> None:
        """Load the translation model, once, when translation is on."""
        if self.translator is not None and self.settings_store.current.translation_enabled:
            self.translator.start()
            self.on_translation_status(self.translator.state, self.translator.detail)

    def schedule_translation(self, *, debounce: bool = True) -> None:
        """Wait for typewriter settle, or translate immediately when the line jumped."""
        self.translate_timer.stop()
        line = self.dialogue
        if not self.translation_applies(line):
            self.translated = None
            self.translation_id = None
            self.translation_source = None
            self.translation.set_status("")
            return
        if debounce:
            self.translate_timer.start(self.TRANSLATE_SETTLE_MS)
        else:
            self.request_translation()

    def request_translation(self) -> None:
        """Ask for the translation of the line on screen, and say so while waiting."""
        self.translated = None
        self.translation_id = None
        line = self.dialogue
        if not self.translation_applies(line):
            self.translation.set_status("")
            return
        self.ensure_translator_started()
        # No usable model: say why, and send nothing. The original line is already on screen.
        if self.translator.state == translation_states.UNAVAILABLE:
            self.translation.set_status(panel_states.UNAVAILABLE, self.translator.detail)
            return
        if self.translator.state == translation_states.ERROR:
            self.translation.set_status(panel_states.ERROR, self.translator.detail)
            return
        loading = self.translator.state == translation_states.INITIALIZING
        self.translation.set_status(panel_states.INITIALIZING if loading else panel_states.TRANSLATING)
        # The speaker's name is translated too, but the original always stays.
        texts = [line.full_original, line.speaker.name_original]
        self.translation_source = (texts[0], texts[1])
        self.translation_id = self.translator.submit(
            texts,
            line.language,
            self.settings_store.current.translation_traditional,
            self.settings_store.current.translation_target_language,
        )
        self.refresh_translation()

    def cancel_translation(self) -> None:
        """Forget the translation and make any that is still being worked on stale."""
        self.translation_id = None
        self.translation_source = None
        self.translated = None
        self.translation.set_status("")
        if self.translator is not None:
            self.translator.invalidate()

    def with_translation(self, line: DialogueLine) -> DialogueLine:
        """`line` with the translation that is on screen filled in (if there is one)."""
        if self.translated is None:
            return line
        text, name = self.translated
        # A "translation" identical to the original (a name the model left alone) adds nothing.
        if name == line.speaker.name_original:
            name = ""
        target = self.settings_store.current.translation_target_language
        pronunciation = None
        if name:
            # Model often returns a title with the name; keep just the name and add pinyin when
            # the chosen output language is Chinese.
            parsed = parse_speaker(name, target)
            name = parsed.name_original
            pronunciation = parsed.pronunciation
        speaker = line.speaker.model_copy(
            update={"name_localized": name or None, "pronunciation_localized": pronunciation}
        )
        return line.model_copy(update={"translation_natural": text, "speaker": speaker})

    def line_for_display(self) -> DialogueLine:
        """What the HUD widgets show: selected translation above, game text in the bottom panel.

        The stored `self.dialogue` keeps the OCR text as `full_original` and the selected output as
        `translation_natural`. For display we annotate Chinese output, put the original into the
        bottom panel, and use a status placeholder above while the output is pending.
        """
        line = self.with_translation(self.dialogue)
        chinese = line.translation_natural
        if not self.translation_applies(line):
            return line
        target = self.settings_store.current.translation_target_language
        target_is_chinese = get_language(target).chinese
        speaker = line.speaker
        if not target_is_chinese:
            # Pinyin belongs to Chinese output; don't leave source-name pronunciation visible
            # while this HUD is translating into English.
            speaker = speaker.model_copy(
                update={"pronunciation": None, "pronunciation_localized": None}
            )
        if not chinese:
            if self.translation.state == panel_states.UNAVAILABLE:
                placeholder = t("Translation unavailable")
            elif self.translation.state == panel_states.ERROR:
                placeholder = t("Translation failed")
            elif self.translation.state == panel_states.INITIALIZING:
                placeholder = t("Loading translation model…")
            else:
                placeholder = t("Translating…")
            pending = dialogue_from_ocr(
                speaker.name_localized or speaker.name_original,
                placeholder,
                self.live.lexicon if self.live is not None else None,
                "en",  # status text is never annotated with pinyin
            )
            return pending.model_copy(
                update={
                    "speaker": speaker,
                    "translation_natural": line.full_original,
                }
            )
        if target_is_chinese:
            target = "zh-Hant" if self.settings_store.current.translation_traditional else "zh-Hans"
        main = dialogue_from_ocr(
            speaker.name_localized or speaker.name_original,
            chinese,
            self.live.lexicon if self.live is not None else None,
            target,
        )
        return main.model_copy(
            update={
                "speaker": speaker,
                "translation_natural": line.full_original,  # bottom panel: the game text
                "language": target,
            }
        )

    def line_for_learning(self, display: DialogueLine | None = None) -> DialogueLine:
        """Attach Chinese study data to an English translation when the source is Chinese."""
        display = display or self.line_for_display()
        source = self.dialogue
        if not (
            self.settings_store.current.translation_target_language == "en"
            and get_language(source.language).chinese
            and source.translation_natural
        ):
            return display
        return display.model_copy(
            update={
                "vocabulary": source.vocabulary,
                "segments": source.segments,
                "translation_literal": source.translation_literal,
                "grammar": source.grammar,
            }
        )


    def on_translation_result(self, result) -> None:
        """A translation arrived. It is used only if it is for the line on screen right now."""
        if result.request_id != self.translation_id:
            return  # for a line that is gone, or from before the language changed
        line = self.dialogue
        expected = (line.full_original, line.speaker.name_original)
        if self.translation_source is not None and self.translation_source != expected:
            self.schedule_translation(debounce=False)
            return
        if result.error:
            # The original text stays; the panel says that translating failed.
            self.translation.set_status(panel_states.ERROR, result.error)
        else:
            self.translated = (tuple(result.texts) + ("", ""))[:2]
            self.translation.set_status(panel_states.CACHED if result.cached else "")
            self.dialogue = self.with_translation(self.dialogue)
            if self.journal is not None:
                target = self.settings_store.current.translation_target_language
                self.history_entry_id = self.journal.record_dialogue(
                    self.dialogue.speaker.name_original,
                    self.dialogue.full_original,
                    translation=self.translated[0],
                    source_language=self.dialogue.language,
                    target_language=target,
                    record_id=self.history_entry_id,
                )
                self.record_chinese_translation(self.translated[0], target)
        self.speaker_card.set_speaker(self.dialogue.speaker)
        self.refresh_translation()
        self.arm_auto_reveal(self.settings_store.current)

    @staticmethod
    def same_growing_dialogue(
        old_speaker: str, old_line: str, new_speaker: str, new_line: str
    ) -> bool:
        """Keep one history card while OCR grows or lightly corrects the same sentence."""
        if old_speaker != new_speaker:
            return False
        old = " ".join(old_line.casefold().split())
        new = " ".join(new_line.casefold().split())
        if not old or not new:
            return False
        if old.startswith(new) or new.startswith(old):
            return True
        return min(len(old), len(new)) >= 8 and SequenceMatcher(None, old, new).ratio() >= 0.90

    def record_settled_dialogue(self, speaker: str, line: str) -> None:
        """Save one dialogue encounter before translation; later fill the translation in."""
        if self.journal is None:
            return
        if self.history_entry_id is None:
            self.history_entry_id = uuid4().hex
        target = self.settings_store.current.translation_target_language
        self.history_entry_id = self.journal.record_dialogue(
            speaker,
            line,
            source_language=self.dialogue.language,
            target_language=target,
            record_id=self.history_entry_id,
        )
        # For Chinese-source scenes, save the OCR'd words even if translation is turned off or
        # the selected output language is another language.
        if get_language(self.dialogue.language).chinese:
            self.journal.record_line(self.dialogue)

    def record_chinese_translation(self, text: str, target_language: str) -> None:
        """Feed Chinese output to the vocabulary journal for non-Chinese game languages."""
        if (
            self.journal is None
            or not text
            or get_language(self.dialogue.language).chinese
            or not get_language(target_language).chinese
        ):
            return
        language = "zh-Hant" if (
            target_language == "zh-Hant" or self.settings_store.current.translation_traditional
        ) else "zh-Hans"
        chinese_line = dialogue_from_ocr(
            self.dialogue.speaker.name_original, text, self.dictionary, language
        )
        self.journal.record_line(chinese_line)

    def on_translation_status(self, state: str, detail: str) -> None:
        """The model finished loading, or could not be loaded."""
        if state == translation_states.UNAVAILABLE:
            self.translation_id = None
            self.translation.set_status(panel_states.UNAVAILABLE, detail)
        elif state == translation_states.ERROR:
            self.translation_id = None
            self.translation.set_status(panel_states.ERROR, detail)
        elif state == translation_states.READY and self.translation.state == panel_states.INITIALIZING:
            # Loaded while a request was already waiting: it is being translated now.
            self.translation.set_status(panel_states.TRANSLATING)
        self.refresh_translation()

    def on_translation_options_changed(self, settings: AppSettings) -> None:
        """Translation was switched on or off, or its script changed: translate the line again."""
        self.ensure_translator_started()
        if self.last_ocr is None:
            return
        self.dialogue = self.live.build(*self.last_ocr)  # without the old translation
        self.request_translation()  # the caller redraws the whole HUD right after

    def refresh_translation(self) -> None:
        """Redraw the line and the bottom panel once a translation arrives (or fails)."""
        settings = self.settings_store.current
        display = self.line_for_display()
        self.annotated.set_dialogue(display, settings)
        self.translation.set_dialogue(display, settings)
        study_line = self.line_for_learning(display)
        self.vocab.set_dialogue(study_line, show_details=settings.vocabulary_show_details)
        self.breakdown.set_dialogue(
            study_line,
            show_details=settings.vocabulary_show_details,
            show_grammar=settings.show_grammar_notes,
        )
        self.speaker_card.set_speaker(display.speaker)
        self.update_dialogue_blocks()
        self.fit_height()
        # Wait for the selected translation before auto-playing it.
        self.schedule_autoplay()

    # ------------------------------------------------------------------ voice

    # Wait this long after the last OCR update before auto-playing or translating, so progressive
    # typewriter reads do not restart TTS / Marian on every new character.
    AUTOPLAY_SETTLE_MS = 650
    TRANSLATE_SETTLE_MS = 650
    # Extra wait after `dialogue_ready` before translating. The capture worker already requires
    # repeated OCR text and a short quiet period, so this stays at 0 to avoid adding latency.
    TRANSLATE_VERIFY_MS = 0

    def listen_text(self) -> str:
        """What the Listen button speaks: the selected translation, otherwise the OCR line."""
        if self.settings_store.current.tts_read_original:
            return self.dialogue.full_original
        return self.dialogue.translation_natural or self.dialogue.full_original

    def autoplay_text(self) -> str:
        """Speak the selected output once ready, otherwise speak the source line."""
        if self.settings_store.current.tts_read_original:
            return self.dialogue.full_original
        if self.translation_applies(self.dialogue):
            return self.dialogue.translation_natural
        return self.dialogue.full_original

    def speech_language(self) -> str:
        """Language of the text currently shown in the main dialogue area."""
        if self.settings_store.current.tts_read_original:
            return self.dialogue.language
        if self.translation_applies(self.dialogue) and self.dialogue.translation_natural:
            target = self.settings_store.current.translation_target_language
            if get_language(target).chinese:
                return "zh-Hant" if self.settings_store.current.translation_traditional else "zh-Hans"
            return target
        return self.dialogue.language

    def sentence_speed(self) -> float:
        return speech_service.speed_from_percent(self.settings_store.current.tts_speed)

    def word_speed(self) -> float:
        return speech_service.word_speed_from_percent(self.settings_store.current.tts_speed)

    def schedule_autoplay(self) -> None:
        """Restart the auto-play timer when a line updates; no-op if the setting is off."""
        self.autoplay_timer.stop()
        if not self.settings_store.current.tts_autoplay or self.speech is None:
            return
        if not speech_service.supports_language(self.speech_language()):
            return  # e.g. Thai without a matching installed macOS voice
        if not self.autoplay_text():
            return  # wait until the translation is ready (or the source line is speakable)
        self.autoplay_timer.start(self.AUTOPLAY_SETTLE_MS)

    def autoplay_line(self) -> None:
        """Speak the current line after the settle delay (Settings > Learning > Auto-play)."""
        if not self.settings_store.current.tts_autoplay or self.speech is None:
            return
        text = self.autoplay_text()
        if not text or self.speech.is_active():
            return
        self.speech.speak(
            text,
            self.sentence_speed(),
            self.speech_language(),
            speaker_name=self.dialogue.speaker.name_localized or self.dialogue.speaker.name_original,
            voice_gender=self.settings_store.current.tts_voice_gender,
        )

    def on_listen_clicked(self) -> None:
        """The speaker button: read the whole line out loud, or stop if it is already speaking."""
        if self.speech is None:
            return
        self.autoplay_timer.stop()  # a manual press cancels a pending auto-play
        if self.speech.is_active():
            self.speech.stop()
        elif text := self.listen_text():
            self.speech.speak(
                text,
                self.sentence_speed(),
                self.speech_language(),
                speaker_name=self.dialogue.speaker.name_localized or self.dialogue.speaker.name_original,
                voice_gender=self.settings_store.current.tts_voice_gender,
            )

    def on_listen_word(self, word: str, language: str | None = None) -> None:
        """Speak one clicked word, using the word's own language when it is Chinese."""
        if self.speech is not None:
            self.autoplay_timer.stop()
            if language is None:
                if has_hanzi(word):
                    source_language = self.dialogue.language
                    if get_language(source_language).chinese:
                        language = source_language
                    elif get_language(self.settings_store.current.translation_target_language).chinese:
                        language = (
                            "zh-Hant"
                            if self.settings_store.current.translation_traditional
                            else "zh-Hans"
                        )
                    else:
                        language = "zh-Hans"
                else:
                    language = self.speech_language()
            self.speech.speak(
                word,
                self.word_speed(),
                language,
                speaker_name=self.dialogue.speaker.name_localized or self.dialogue.speaker.name_original,
                voice_gender=self.settings_store.current.tts_voice_gender,
            )

    def stop_speaking(self) -> None:
        """Silence the voice (a new line arrived, or dialogue closed)."""
        if self.speech is not None and self.speech.is_active():
            self.speech.stop()

    def on_speech_state(self, state: str, detail: str) -> None:
        """Show what the voice is doing on the Listen button."""
        active = state in (speech_service.DOWNLOADING, speech_service.GENERATING, speech_service.PLAYING)
        self.listen_btn.setChecked(active)
        tips = {
            speech_service.DOWNLOADING: f"{t('Downloading voice model…')} {detail}%",
            speech_service.GENERATING: t("Preparing voice…"),
            speech_service.PLAYING: t("Stop"),
            speech_service.FAILED: f"{t('Voice unavailable')}: {detail}" if detail else t("Voice unavailable"),
        }
        tip = tips.get(state, t("Listen"))
        self.listen_btn.setToolTip(tip)
        self.listen_btn.setAccessibleName(tip)

    def open_settings(self) -> None:
        from src.ui.settings.window import SettingsWindow

        if self.settings_window is None:
            self.settings_window = SettingsWindow(
                self.settings_store,
                on_reset_position=self.reset_dock_offset,
                on_quit=QApplication.quit,
            )
            self.settings_window.visibility_changed.connect(self.refresh_visibility)
        bring_to_front(self.settings_window)

    def open_journal(self) -> None:
        """Open the adventurer's journal (created the first time it is needed)."""
        if self.journal is None:
            return
        from src.ui.journal.window import JournalWindow

        if self.journal_window is None:
            self.journal_window = JournalWindow(self.journal, self.speech, self.settings_store)
            self.journal_window.visibility_changed.connect(self.refresh_visibility)
        bring_to_front(self.journal_window)
