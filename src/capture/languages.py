"""The languages Genshin's dialogue can be read in, and which OCR model reads each one.

The game's text language is chosen in the HUD (the language button in the speaker row) and in
Settings > Languages. It decides three things:

    1. which PaddleOCR recognition model reads the screen   (`get_ocr_model`)
    2. how the line is split into words                       (`Language.chinese`, `Language.spaced`)
    3. which local TTS model or system voice can speak it         (`src/services/speech.py`)

Only four different models are needed for the fourteen languages, because the main
PP-OCRv6 model covers every Latin-script language plus Chinese and Japanese.

This module is plain data with no heavy imports, so the interface can use it freely.
"""

from __future__ import annotations

from dataclasses import dataclass

# Which model reads which language. Several languages share a model.
OCR_MODELS: dict[str, str] = {
    "zh-Hans": "PP-OCRv6_small_rec",
    "zh-Hant": "PP-OCRv6_small_rec",
    "ja": "PP-OCRv6_small_rec",
    "en": "PP-OCRv6_small_rec",
    "fr": "PP-OCRv6_small_rec",
    "de": "PP-OCRv6_small_rec",
    "es": "PP-OCRv6_small_rec",
    "pt": "PP-OCRv6_small_rec",
    "id": "PP-OCRv6_small_rec",
    "vi": "PP-OCRv6_small_rec",
    "tr": "PP-OCRv6_small_rec",
    "ko": "korean_PP-OCRv5_mobile_rec",
    "ru": "eslav_PP-OCRv5_mobile_rec",
    "th": "th_PP-OCRv5_mobile_rec",
}

DEFAULT_LANGUAGE = "zh-Hans"

# Language codes used by older versions of the settings file.
OLD_CODES = {"zh-CN": "zh-Hans", "zh": "zh-Hans"}


@dataclass(frozen=True)
class Language:
    """One game text language."""

    code: str  # key of OCR_MODELS
    name: str  # the language's own name, so people can always find theirs
    chinese: bool = False  # gets word breakdowns: pinyin, dictionary, grammar notes
    spaced: bool = True  # words are separated by spaces (False for Japanese and Thai)
    voice: bool = False  # a bundled voice model can speak it; Thai uses installed macOS voices


# Menu order: Chinese first (the language this app is built around), then Genshin's other
# text languages roughly by how many people play in them.
LANGUAGES: tuple[Language, ...] = (
    Language("zh-Hans", "简体中文", chinese=True, spaced=False, voice=True),
    Language("zh-Hant", "繁體中文", chinese=True, spaced=False, voice=True),
    Language("ja", "日本語", spaced=False, voice=True),
    Language("ko", "한국어", voice=True),
    Language("en", "English", voice=True),
    Language("fr", "Français", voice=True),
    Language("de", "Deutsch", voice=True),
    Language("es", "Español", voice=True),
    Language("pt", "Português", voice=True),
    Language("ru", "Русский", voice=True),
    Language("id", "Bahasa Indonesia", voice=True),
    Language("vi", "Tiếng Việt", voice=True),
    Language("tr", "Türkçe", voice=True),
    Language("th", "ไทย", spaced=False),
)

BY_CODE: dict[str, Language] = {language.code: language for language in LANGUAGES}


def normalise(code: str) -> str:
    """A language code this module knows: old codes are converted, unknown ones become the default."""
    code = OLD_CODES.get(code, code)
    return code if code in BY_CODE else DEFAULT_LANGUAGE


def get_language(code: str) -> Language:
    """The `Language` for a code (see `normalise` for what happens to unknown codes)."""
    return BY_CODE[normalise(code)]


def get_ocr_model(language: str) -> str:
    """The name of the PaddleOCR recognition model that reads `language`.

        get_ocr_model("ja")  -> "PP-OCRv6_small_rec"
        get_ocr_model("ko")  -> "korean_PP-OCRv5_mobile_rec"
    """
    return OCR_MODELS[normalise(language)]


def choices() -> list[tuple[str, str]]:
    """(code, own name) for every language, in menu order. Used to fill drop-downs."""
    return [(language.code, language.name) for language in LANGUAGES]
