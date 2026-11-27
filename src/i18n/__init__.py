"""HUD interface language. English text is the key; a missing entry falls back to English.

    from src.i18n import t
    label.setText(t("Settings"))

The catalogs live next to this file (zh_cn.py, ja.py), each a `STRINGS` dict mapping the
English text to its translation. The language is chosen in Settings > Languages and applied
through `apply_theme` (src/theme/apply.py) -> `set_language`.

Because `t()` reads the current language each time it is called, widgets must call it again
(usually in an `apply_settings` / `retranslate` method) after the language changes; text set
once at construction stays in the old language.

This only covers the app's own interface. The Chinese dialogue being studied is never passed
through here.
"""

from __future__ import annotations

from src.i18n import ja, zh_cn

# code -> name written in that language
# Order is the order shown in the settings drop-down. Writing each name in its own language
# lets someone find theirs even when the interface is in a language they cannot read.
LANGUAGES: list[tuple[str, str]] = [
    ("en", "English"),
    ("zh-CN", "简体中文"),
    ("ja", "日本語"),
]

# English has no catalog: the keys already are the English text.
CATALOGS: dict[str, dict[str, str]] = {"zh-CN": zh_cn.STRINGS, "ja": ja.STRINGS}
current_language = "en"


def set_language(code: str) -> None:
    """Make `code` the interface language; unknown codes (e.g. from an old settings file) mean English."""
    global current_language
    current_language = code if code in dict(LANGUAGES) else "en"


def language() -> str:
    """The current interface language code, e.g. "en" or "zh-CN"."""
    return current_language


def t(text: str) -> str:
    """Translate `text` into the current HUD language."""
    # Fast path: English (or empty text) needs no lookup. Otherwise use the catalog entry,
    # or the English text itself if this string has not been translated yet.
    if not text or current_language == "en":
        return text
    return CATALOGS.get(current_language, {}).get(text, text)
