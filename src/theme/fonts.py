"""System-fallback typography. Read DIALOGUE_FONT as `fonts.DIALOGUE_FONT`; it follows the setting.

All values are CSS-style font stacks for Qt stylesheets: Qt tries each family in order and
uses the first one installed. The stacks include common macOS and Windows fonts, including
Chinese system fonts, so text remains readable on either desktop platform.
"""

# Interface text. The first available face wins: San Francisco on macOS, Segoe UI on Windows.
UI_FONT = (
    '-apple-system, "SF Pro Text", "SF Pro Display", '
    '"Helvetica Neue", "Segoe UI", Arial, "PingFang SC", "Microsoft YaHei UI", "Lucida Grande"'
)

# key -> (label shown in settings, CSS font stack for the Chinese line)
# The key is stored in settings (see Settings > Appearance). Every stack falls back to
# Chinese-capable faces available across common macOS and Windows installations.
DIALOGUE_FONTS: dict[str, tuple[str, str]] = {
    "default": (
        "PingFang — clean sans",
        '"PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "Songti SC", "STSong", "Lucida Grande"',
    ),
    "songti": ("Songti — classic serif", '"Songti SC", "SimSun", "STSong", "PingFang SC", "Microsoft YaHei UI"'),
    "kaiti": ("Kaiti — brush calligraphy", '"Kaiti SC", "KaiTi", "STKaiti", "PingFang SC", "Microsoft YaHei UI"'),
    "heiti": ("Heiti — heavy sans", '"Heiti SC", "Microsoft YaHei UI", "STHeiti", "PingFang SC"'),
    "yuanti": ("Yuanti — rounded", '"Yuanti SC", "Microsoft YaHei UI", "PingFang SC"'),
}

# The font currently used for hanzi in the dialogue line. Replaced by `set_dialogue_font`.
DIALOGUE_FONT = DIALOGUE_FONTS["default"][1]
# Pinyin and English translation use the interface font.
PINYIN_FONT = UI_FONT
TRANSLATION_FONT = UI_FONT


def set_dialogue_font(key: str) -> None:
    """Switch DIALOGUE_FONT to the stack for `key`; unknown keys fall back to "default".

    This rebinds the module attribute, which is why callers must read `fonts.DIALOGUE_FONT`
    each time rather than importing the name once.
    """
    global DIALOGUE_FONT
    DIALOGUE_FONT = DIALOGUE_FONTS.get(key, DIALOGUE_FONTS["default"])[1]
