"""The HUD fits its height to the text, and stays usable when the text needs scrolling."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from src.models.settings import AppSettings, SettingsStore  # noqa: E402
from src.services.lexicon import Lexicon  # noqa: E402
from src.services.live import LiveDialogue  # noqa: E402
from src.services.ocr_dialogue import preview_dialogue  # noqa: E402
from src.ui.overlay.window import MIN_PANEL_HEIGHT, OverlayWindow  # noqa: E402

SHORT_LINE = "你好。"
MEDIUM_LINE = "欢迎来到蒙德城，旅行者！今天想去哪里冒险呢？我可以给你带路。" * 2
HUGE_LINE = "欢迎来到蒙德城，旅行者！今天想去哪里冒险呢？" * 40


class MemoryStore(SettingsStore):
    """Settings that never touch the user's saved preferences."""

    def __init__(self):
        self.current = AppSettings()
        self.listeners = []

    def update(self, **changes):
        for key, value in changes.items():
            setattr(self.current, key, value)
        self.notify()


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def hud(app):
    store = MemoryStore()
    window = OverlayWindow(preview_dialogue(), Lexicon(), store)
    window.attach_live(LiveDialogue(store))
    window.apply_size(500, 560)  # a slot as tall as a real game window would give
    window.show()
    app.processEvents()
    yield window
    window.close()


def show(hud, app, line):
    hud.show_live_dialogue("派蒙", line)
    app.processEvents()


def test_waiting_card_is_shown_only_while_there_is_no_dialogue(hud, app):
    show(hud, app, SHORT_LINE)
    hud.set_dialogue_visible(False)  # clears the line, as capture does when dialogue ends
    app.processEvents()
    assert hud.idle_state.isVisibleTo(hud)
    assert not hud.annotated.isVisibleTo(hud)
    assert not hud.translation.isVisibleTo(hud)

    show(hud, app, SHORT_LINE)
    assert not hud.idle_state.isVisibleTo(hud)
    assert hud.annotated.isVisibleTo(hud)
    # The default game language is Chinese, which needs no translation, so that section stays
    # hidden (translated languages are covered in test_translation_hud.py).
    assert not hud.translation.isVisibleTo(hud)


def test_waiting_card_explains_capture_problems(hud, app):
    for state, expected in [("blocked", "Screen Recording"), ("offline", "not running")]:
        hud.idle_state.set_state(state)
        assert expected in hud.idle_state.hint.text()
        assert not hud.idle_state.hint.isHidden()


def test_hud_grows_to_fit_the_problem_hint_without_scrolling(hud, app):
    show(hud, app, SHORT_LINE)
    hud.set_dialogue_visible(False)
    hud.set_capture_state("live")
    app.processEvents()
    waiting_height = hud.height()

    hud.set_capture_state("no_permission")  # the card gains a second line
    app.processEvents()
    assert hud.height() > waiting_height
    assert hud.scrolling_page() is None


def test_waiting_state_is_a_single_quiet_line(hud, app):
    hud.idle_state.set_state("waiting")
    assert hud.idle_state.hint.isHidden()
    assert "Waiting" in hud.idle_state.title.text()


def test_waiting_card_hud_is_compact(hud, app):
    show(hud, app, MEDIUM_LINE)
    with_text = hud.height()
    hud.set_dialogue_visible(False)
    app.processEvents()
    assert hud.height() < with_text


def test_default_text_sizes_are_the_smaller_ones():
    defaults = AppSettings()
    assert (defaults.original_font_size, defaults.pronunciation_font_size, defaults.translation_font_size) == (19, 12, 13)


def test_height_follows_the_text(hud, app):
    show(hud, app, SHORT_LINE)
    short = hud.height()
    show(hud, app, MEDIUM_LINE)
    medium = hud.height()
    assert MIN_PANEL_HEIGHT <= short < medium <= 560


def test_hud_shrinks_back_after_a_long_line(hud, app):
    show(hud, app, SHORT_LINE)
    short = hud.height()
    show(hud, app, MEDIUM_LINE)
    show(hud, app, SHORT_LINE)
    assert hud.height() == short


def test_text_beyond_the_ceiling_scrolls_and_keeps_the_hud_clickable(hud, app):
    show(hud, app, SHORT_LINE)
    assert hud.scrolling_page() is None  # fits, nothing to scroll

    show(hud, app, HUGE_LINE)
    assert hud.height() == 560
    area = hud.scrolling_page()
    assert area is not None and area.verticalScrollBar().maximum() > 0

    # Over the scrollbar the HUD must stay solid and take clicks instead of fading out.
    scrollbar = area.verticalScrollBar()
    centre = scrollbar.mapToGlobal(QPoint(scrollbar.width() // 2, scrollbar.height() // 2))
    assert hud.is_handle_at(centre)


def center_of(widget):
    """Global position of the middle of `widget`, as the hover poll would see the cursor."""
    return widget.mapToGlobal(widget.rect().center())


def test_every_control_stays_visible_under_the_hover_fade(hud, app):
    """Hide-on-hover must never fade the HUD out from under a control you are reaching for."""
    show(hud, app, SHORT_LINE)
    controls = [
        hud.header_bar,
        hud.language_selector,
        hud.mode_selector,
        hud.header_bar.tab_bar,
        hud.header_bar.settings_btn,
    ]
    for control in controls:
        assert control.isVisibleTo(hud)
        assert hud.is_handle_at(center_of(control)), control.objectName() or type(control).__name__


def test_the_gap_between_two_controls_stays_visible_too(hud, app):
    """Crossing from one chip to the next must not flicker the HUD out for a moment."""
    show(hud, app, SHORT_LINE)
    language, mode = hud.language_selector, hud.mode_selector
    gap = QPoint((language.mapToGlobal(language.rect().topRight()).x() + mode.mapToGlobal(QPoint(0, 0)).x()) // 2,
                 center_of(language).y())
    assert hud.is_handle_at(gap)


def test_waiting_hud_is_just_header_and_controls_without_a_repeated_status(hud, app):
    show(hud, app, SHORT_LINE)
    hud.set_dialogue_visible(False)
    app.processEvents()
    assert hud.idle_state.banner.isVisibleTo(hud)
    assert not hud.status_badge.isVisibleTo(hud)  # the banner already says "waiting"
    assert not hud.idle_state.hint.isVisibleTo(hud)
    # Compact: header + rule + one row of controls, nothing empty under them.
    assert hud.height() < MIN_PANEL_HEIGHT


def test_only_buttons_take_clicks(hud, app):
    """Everything else is click-through, so the game underneath stays usable."""
    show(hud, app, SHORT_LINE)
    buttons = [
        hud.header_bar.tab_bar,
        hud.header_bar.settings_btn,
        hud.header_bar.lock_btn,
        hud.language_selector,
        hud.mode_selector,
    ]
    for button in buttons:
        assert hud.is_button_at(center_of(button)), type(button).__name__

    # Empty header space, the speaker card and the dialogue text are not buttons.
    header = hud.header_bar
    empty = header.mapToGlobal(QPoint((header.tab_bar.geometry().right() + header.settings_btn.geometry().left()) // 2,
                                      header.height() // 2))
    assert hud.is_handle_at(empty)  # still visible (part of the strip) ...
    assert not hud.is_button_at(empty)  # ... but clicks pass through
    assert not hud.is_button_at(center_of(hud.annotated))
