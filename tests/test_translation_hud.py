"""The HUD shows each line at once, then fills in its translation when the right one arrives.

The translator here is a stand-in whose results are delivered by hand, so the tests decide
exactly when (and in what order) translations arrive.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import QObject, pyqtSignal  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from src.models.settings import AppSettings, SettingsStore  # noqa: E402
from src.services.lexicon import Lexicon  # noqa: E402
from src.services.live import LiveDialogue  # noqa: E402
from src.services.ocr_dialogue import preview_dialogue  # noqa: E402
from src.services.translation.worker import (  # noqa: E402
    ERROR,
    INITIALIZING,
    READY,
    UNAVAILABLE,
    TranslationResult,
)
from src.ui.overlay.window import OverlayWindow  # noqa: E402

JAPANESE = "旅人、モンドへようこそ！"


class MemoryStore(SettingsStore):
    def __init__(self, **values):
        self.current = AppSettings(**values)
        self.listeners = []

    def update(self, **changes):
        for key, value in changes.items():
            setattr(self.current, key, value)
        self.notify()


class ManualTranslator(QObject):
    """Looks like a `TranslationWorker`, but only answers when the test says so."""

    result = pyqtSignal(object)
    status = pyqtSignal(str, str)

    def __init__(self, state=READY, detail=""):
        super().__init__()
        self.state, self.detail = state, detail
        self.requests = []  # (request_id, texts, language, traditional)
        self.next_id = 0
        self.invalidated = 0
        self.started = False
        self.beam_size = 2

    def start(self):
        self.started = True

    def set_beam_size(self, beam_size):
        self.beam_size = beam_size

    def submit(self, texts, source_language, traditional_chinese=False):
        self.next_id += 1
        self.requests.append((self.next_id, tuple(texts), source_language, traditional_chinese))
        return self.next_id

    def invalidate(self):
        self.invalidated += 1

    def answer(self, request_id, texts, cached=False, error=None):
        self.result.emit(TranslationResult(request_id, tuple(texts), cached, error))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make_hud(app):
    windows = []

    def make(translator, **settings):
        store = MemoryStore(source_language="ja", **settings)
        window = OverlayWindow(preview_dialogue(), Lexicon(), store)
        window.attach_live(LiveDialogue(store))
        window.attach_translation(translator)
        window.apply_size(500, 560)
        window.TRANSLATE_VERIFY_MS = 0  # no real-time wait in tests
        window.show()
        app.processEvents()
        windows.append(window)
        return window, store

    yield make
    for window in windows:
        window.close()


def show(hud, app, line=JAPANESE, speaker="パイモン"):
    # Progressive OCR then settle — translation only runs after OCR finishes.
    hud.show_live_dialogue(speaker, line)
    hud.translate_settled_dialogue(speaker, line)
    app.processEvents()


def test_original_shows_at_once_and_translation_fills_in_later(make_hud, app):
    translator = ManualTranslator()
    hud, _ = make_hud(translator)
    show(hud, app)
    assert hud.dialogue.full_original == JAPANESE  # the original is up before any translation
    assert hud.translation.natural.text() == "Translating…"
    assert hud.translation.state == "translating"

    request_id, texts, language, _ = translator.requests[0]
    assert language == "ja" and texts[0] == JAPANESE and texts[1] == "パイモン"  # line and name
    translator.answer(request_id, ["旅行者，欢迎来到蒙德！", "派蒙", ""])
    app.processEvents()
    # Chinese is the main (annotated) line; the original sits in the bottom panel.
    assert "旅行者" in hud.line_for_display().full_original
    assert hud.translation.natural.text() == JAPANESE
    assert hud.dialogue.full_original == JAPANESE  # the stored original is never replaced
    assert hud.dialogue.translation_natural == "旅行者，欢迎来到蒙德！"
    assert hud.dialogue.speaker.name_original == "パイモン"  # stored original is kept
    assert hud.dialogue.speaker.name_localized == "派蒙"
    # The card shows only the Chinese name, not パイモン beside it.
    assert hud.speaker_card.name_label.text() == "派蒙"
    assert hud.speaker_card.detail.text() == ""


def test_an_old_translation_never_appears_under_new_dialogue(make_hud, app):
    translator = ManualTranslator()
    hud, _ = make_hud(translator)
    show(hud, app, "最初の台詞")
    first_id = translator.requests[-1][0]
    translator.answer(first_id, ["第一句", "", ""])
    app.processEvents()
    assert "第一句" in hud.line_for_display().full_original
    assert hud.translation.natural.text() == "最初の台詞"

    show(hud, app, "次の台詞")  # new dialogue: the old translation must be gone at once
    assert hud.dialogue.translation_natural == ""
    assert hud.translation.natural.text() == "Translating…"

    translator.answer(first_id, ["第一句", "", ""])  # a late duplicate of the old one
    app.processEvents()
    assert hud.dialogue.translation_natural == ""

    translator.answer(translator.requests[-1][0], ["第二句", "", ""])
    app.processEvents()
    assert "第二句" in hud.line_for_display().full_original
    assert hud.translation.natural.text() == "次の台詞"


def test_a_slow_result_for_an_earlier_line_is_ignored(make_hud, app):
    translator = ManualTranslator()
    hud, _ = make_hud(translator)
    show(hud, app, "一つ目")
    show(hud, app, "二つ目")
    stale, current = translator.requests[0][0], translator.requests[1][0]
    translator.answer(stale, ["旧", "", ""])
    app.processEvents()
    assert hud.dialogue.translation_natural == ""
    translator.answer(current, ["新", "", ""])
    app.processEvents()
    assert hud.dialogue.translation_natural == "新"


def test_closing_the_dialogue_makes_pending_translations_stale(make_hud, app):
    translator = ManualTranslator()
    hud, _ = make_hud(translator)
    show(hud, app)
    request_id = translator.requests[0][0]
    hud.set_dialogue_visible(False)  # the dialogue closed
    app.processEvents()
    assert translator.invalidated >= 1
    translator.answer(request_id, ["迟到的翻译", "", ""])
    app.processEvents()
    assert hud.dialogue.translation_natural == "" and hud.is_idle()


def test_changing_the_game_language_invalidates_pending_work(make_hud, app):
    translator = ManualTranslator()
    hud, store = make_hud(translator)
    show(hud, app)
    request_id = translator.requests[0][0]
    store.update(source_language="ko")
    app.processEvents()
    assert translator.invalidated >= 1 and hud.is_idle()
    translator.answer(request_id, ["旧语言的翻译", "", ""])
    app.processEvents()
    assert hud.dialogue.translation_natural == ""


def test_a_cached_translation_is_marked_quietly(make_hud, app):
    translator = ManualTranslator()
    hud, _ = make_hud(translator)
    show(hud, app)
    translator.answer(translator.requests[0][0], ["你好", "", ""], cached=True)
    app.processEvents()
    assert hud.translation.status.text() == "Cached" and not hud.translation.status.isHidden()


def test_a_failed_translation_keeps_the_original_and_says_so(make_hud, app):
    translator = ManualTranslator()
    hud, _ = make_hud(translator)
    show(hud, app)
    translator.answer(translator.requests[0][0], [JAPANESE, "", ""], error="model crashed")
    app.processEvents()
    assert hud.dialogue.full_original == JAPANESE
    assert hud.translation.natural.text() == "Translation failed"
    assert hud.translation.natural.toolTip() == "model crashed"


def test_missing_model_shows_how_to_prepare_it_and_the_hud_still_works(make_hud, app):
    translator = ManualTranslator(state=UNAVAILABLE, detail="The translation model has not been prepared yet.")
    hud, _ = make_hud(translator)
    show(hud, app)
    assert translator.requests == []  # nothing is sent to a model that is not there
    assert hud.annotated.isVisibleTo(hud) and hud.dialogue.full_original == JAPANESE
    assert hud.translation.natural.text() == "Translation unavailable"
    assert "prepare_translation_model.py" in hud.translation.status.text()


def test_status_changes_while_a_line_waits(make_hud, app):
    translator = ManualTranslator(state=INITIALIZING)
    hud, _ = make_hud(translator)
    show(hud, app)
    assert hud.translation.natural.text() == "Loading translation model…"
    translator.state = READY
    translator.status.emit(READY, "")
    app.processEvents()
    assert hud.translation.natural.text() == "Translating…"  # the model is up; the request runs
    translator.status.emit(ERROR, "no memory")
    app.processEvents()
    assert hud.translation.natural.text() == "Translation failed"


def test_chinese_dialogue_is_not_translated_and_has_no_translation_section(make_hud, app):
    translator = ManualTranslator()
    hud, store = make_hud(translator)
    store.update(source_language="zh-Hans")
    app.processEvents()
    show(hud, app, "欢迎来到蒙德", speaker="派蒙")
    assert translator.requests == []
    assert not hud.translation.isVisibleTo(hud) and hud.annotated.isVisibleTo(hud)


def test_translation_can_be_switched_off(make_hud, app):
    translator = ManualTranslator()
    hud, store = make_hud(translator, translation_enabled=False)
    show(hud, app)
    assert translator.requests == [] and not hud.translation.isVisibleTo(hud)
    store.update(translation_enabled=True)  # switching it on translates the line on screen
    app.processEvents()
    assert len(translator.requests) == 1 and hud.translation.isVisibleTo(hud)


def test_switching_the_script_translates_the_line_again(make_hud, app):
    translator = ManualTranslator()
    hud, store = make_hud(translator)
    show(hud, app)
    store.update(translation_traditional=True)
    app.processEvents()
    assert [request[3] for request in translator.requests] == [False, True]


def test_the_beam_setting_reaches_the_translator(make_hud, app):
    translator = ManualTranslator()
    hud, store = make_hud(translator)
    store.update(translation_beam_size=4)
    assert translator.beam_size == 4


def test_original_text_stays_the_main_content(make_hud, app):
    hud, _ = make_hud(ManualTranslator())
    show(hud, app)
    assert hud.annotated.isVisibleTo(hud)
    assert [token.text for token in hud.dialogue.tokens]  # the line is still split for display


def test_a_name_the_model_leaves_unchanged_is_not_shown_twice(make_hud, app):
    translator = ManualTranslator()
    hud, _ = make_hud(translator)
    show(hud, app, speaker="Paimon")
    translator.answer(translator.requests[0][0], ["你好", "Paimon", ""])
    app.processEvents()
    assert hud.dialogue.speaker.name_localized is None


def test_lines_without_pinyin_are_one_wrapped_label_and_chinese_keeps_its_tokens(make_hud, app):
    hud, store = make_hud(ManualTranslator())
    show(hud, app, "旅人、モンドへようこそ！" * 6)
    assert hud.annotated.plain_label.isVisibleTo(hud) and not hud.annotated.container.isVisibleTo(hud)
    assert hud.annotated.plain_label.text().startswith("旅人、モンドへ")  # characters rejoined, not spaced out
    wide, narrow = hud.annotated.height_for(500), hud.annotated.height_for(150)
    assert narrow > wide > 0  # it wraps to the width it is given

    store.update(source_language="zh-Hans")
    app.processEvents()
    show(hud, app, "欢迎来到蒙德，旅行者！", speaker="派蒙")
    assert hud.annotated.container.isVisibleTo(hud) and not hud.annotated.plain_label.isVisibleTo(hud)
    assert hud.annotated.tokens  # ruby tokens again


def test_immersion_hides_chinese_not_the_original(make_hud, app):
    """Immersion conceals the Chinese main line; the original stays visible underneath."""
    from src.models.dialogue import LearningMode

    translator = ManualTranslator()
    hud, store = make_hud(translator, learning_mode=LearningMode.IMMERSION)
    show(hud, app)
    translator.answer(translator.requests[0][0], ["旅行者，欢迎来到蒙德！", "派蒙", ""])
    app.processEvents()

    assert hud.chinese_is_concealed()
    assert not hud.annotated.isVisibleTo(hud)  # Chinese hidden
    assert hud.translation.reveal_btn.isVisibleTo(hud)
    assert hud.translation.natural.isVisibleTo(hud)  # original still shown
    assert hud.translation.natural.text() == JAPANESE

    hud.reveal_chinese()
    app.processEvents()
    assert not hud.chinese_is_concealed()
    assert hud.annotated.isVisibleTo(hud)
    assert not hud.translation.reveal_btn.isVisibleTo(hud)
    assert "旅行者" in hud.line_for_display().full_original
