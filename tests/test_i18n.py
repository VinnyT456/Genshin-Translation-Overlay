"""Every visible string in the settings window and HUD chrome has a translation."""

import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QPushButton  # noqa: E402

from src import i18n  # noqa: E402
from src.capture.languages import LANGUAGES  # noqa: E402
from src.models.settings import AppSettings, SettingsStore  # noqa: E402

# Product name and the game languages' own names (shown as "Deutsch", "Español"... on purpose,
# so people can find theirs whatever the interface language is).
ALLOWED = {"Genshin Dialogue Translator", "English"} | {language.name for language in LANGUAGES}
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class MemoryStore(SettingsStore):
    def __init__(self, language):
        self.current = AppSettings(ui_language=language)
        self.listeners = []

    def update(self, **kwargs):  # never touch the user's saved settings
        for key, value in kwargs.items():
            setattr(self.current, key, value)
        self.notify()


def texts(root):
    for cls in (QLabel, QCheckBox, QPushButton):
        for w in root.findChildren(cls):
            yield w.text()
            yield w.toolTip()
    for combo in root.findChildren(QComboBox):
        for i in range(combo.count()):
            yield combo.itemText(i)


def test_catalogs_have_same_keys():
    assert set(i18n.zh_cn.STRINGS) == set(i18n.ja.STRINGS)


@pytest.mark.parametrize("language", ["zh-CN", "ja"])
def test_settings_window_is_fully_translated(app, language):
    from src.ui.settings.window import SettingsWindow

    store = MemoryStore(language)
    window = SettingsWindow(store)
    untranslated = {
        text
        for page in window.pages  # the preview shows demo dialogue, which is data
        for text in texts(page)
        if re.search(r"[A-Za-z]{4,}", text)
        and text not in ALLOWED
        and not CJK.search(text)
        and not text.endswith(("px", "%"))
    }
    i18n.set_language("en")
    assert not untranslated, sorted(untranslated)


@pytest.mark.parametrize("language", ["zh-CN", "ja"])
def test_hud_chrome_is_translated(app, language):
    from src.services.lexicon import Lexicon
    from src.services.ocr_dialogue import preview_dialogue
    from src.ui.overlay.window import OverlayWindow

    store = MemoryStore(language)
    window = OverlayWindow(preview_dialogue(), Lexicon(), store)
    window.header_bar.setObjectName("h")
    chrome = [window.header_bar, window.status_badge, window.mode_selector, window.translation]
    untranslated = {
        text
        for part in chrome
        for text in texts(part)
        if re.search(r"[A-Za-z]{4,}", text)
        and text not in ALLOWED
        and not CJK.search(text)
        and "raveler" not in text
    }
    i18n.set_language("en")
    assert not untranslated, sorted(untranslated)
