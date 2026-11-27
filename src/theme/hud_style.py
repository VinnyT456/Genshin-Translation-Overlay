"""Stylesheets for the HUD panel and the text styles of its dialogue lines.

`hud_stylesheet()` is set on the HUD's `HudPanel` by `OverlayWindow.style_panel`
(src/ui/overlay/window.py), and rebuilt only when the accent colour changes. Widgets opt in to
a rule by setting an object name, e.g. `setObjectName("speakerName")` matches
`QLabel#speakerName` below.

`icon_url()` is shared with src/theme/settings_style.py.
"""

from __future__ import annotations

from src.theme import colors, fonts


def icon_url(name: str, color: str) -> str:
    """Path of a cached SVG icon, for QSS `image: url(...)`.

    Qt stylesheets can only load images from files, not from in-memory icons, so each
    (icon, colour) pair is written once as an SVG file in the cache folder and reused.
    The colour is part of the file name, so a new accent produces a new file.
    """
    # Imported here rather than at the top so importing the theme does not pull in the
    # widgets package; only needed when a stylesheet is actually built.
    from src.paths import CACHE_DIR
    from src.ui.widgets.icons import write_svg

    path = CACHE_DIR / f"{name}-{color.lstrip('#')}.svg"
    if not path.exists():
        write_svg(name, color, path)
    # Forward slashes, as QSS url() expects.
    return path.as_posix()


def hud_stylesheet() -> str:
    """Rules scoped to the HUD panel. The panel's own fill and border are painted (see HudPanel)."""
    # Sections, in order:
    #   - every child of the panel is transparent, so the hand-painted panel shows through
    #   - the thin rule under the header, brand title, speaker name / detail
    #   - header tabs (SegmentedTabs): track, segments, hover and selected pill
    #   - icon buttons in the header (settings, lock)
    #   - "Show translation" button (TranslationPanel)
    #   - rows of the Vocabulary tab
    #   - compact language selectors with a cached chevron icon as their arrow
    #   - scroll areas and an even slimmer scrollbar than the app-wide one, since the HUD is
    #     small and sits over the game
    # `{{ }}` are literal QSS braces inside the f-string.
    return f"""
    QFrame#mainPanel QWidget {{
        background: transparent;
        selection-background-color: {colors.FILL_SELECTED};
        selection-color: {colors.TEXT_PRIMARY};
    }}
    QFrame#hudRule {{
        background: {colors.HAIRLINE};
        border: none;
    }}
    QLabel#hudBrand {{
        color: {colors.TEXT_PRIMARY};
        font-size: 13px;
        font-weight: 600;
    }}
    QLabel#speakerName {{
        color: {colors.ACCENT_GOLD};
        font-size: 16px;
        font-weight: 600;
    }}
    QLabel#speakerDetail {{
        color: {colors.TEXT_SECONDARY};
        font-size: 12px;
    }}

    QFrame#segmented {{
        background: {colors.FILL_SUBTLE};
        border-radius: 8px;
    }}
    QPushButton#segment {{
        background: transparent;
        border: none;
        border-radius: 6px;
        padding: 0 12px;
        color: {colors.TEXT_SECONDARY};
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#segment:hover:!checked {{
        color: {colors.TEXT_PRIMARY};
    }}
    QPushButton#segment:checked {{
        background: {colors.BG_SECONDARY};
        color: {colors.TEXT_PRIMARY};
        border: 1px solid {colors.HAIRLINE_GOLD};
    }}

    QPushButton#hudIconBtn {{
        background: transparent;
        border: none;
        border-radius: 7px;
        padding: 0;
    }}
    QPushButton#hudIconBtn:hover {{
        background: {colors.FILL_HOVER};
    }}
    QPushButton#hudIconBtn:checked {{
        background: {colors.FILL_SELECTED};
    }}

    QPushButton#revealBtn {{
        background: {colors.FILL_SUBTLE};
        border: none;
        border-radius: 7px;
        padding: 5px 10px;
        color: {colors.TEXT_SECONDARY};
        font-size: 13px;
    }}
    QPushButton#revealBtn:hover {{
        background: {colors.FILL_HOVER};
        color: {colors.TEXT_PRIMARY};
    }}

    QWidget#vocabRow {{
        border-radius: 7px;
    }}
    QWidget#vocabRow:hover {{
        background: {colors.FILL_HOVER};
    }}

    QComboBox#languageMenu {{
        background: {colors.FILL_SUBTLE};
        border: 1px solid {colors.HAIRLINE};
        border-radius: 8px;
        padding: 2px 0 2px 9px;
        min-height: 20px;
        color: {colors.TEXT_SECONDARY};
        font-size: 12px;
    }}
    QComboBox#languageMenu:hover, QComboBox#languageMenu:on {{
        background: {colors.FILL_HOVER};
        border-color: {colors.HAIRLINE_GOLD};
        color: {colors.TEXT_PRIMARY};
    }}
    QComboBox#languageMenu::drop-down {{
        border: none;
        width: 20px;
        subcontrol-position: center right;
    }}
    QComboBox#languageMenu::down-arrow {{
        image: url({icon_url('chevron-down', colors.TEXT_SECONDARY)});
        width: 12px;
        height: 12px;
    }}

    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollBar:vertical {{
        width: 10px;
        margin: 2px 0;
        background: transparent;
    }}
    QScrollBar::handle:vertical {{
        background: rgba(236, 229, 216, 0.35);
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed {{
        background: rgba(236, 229, 216, 0.55);
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        height: 0;
        background: none;
    }}
    """


# An inline style fragment (no selector) for `widget.setStyleSheet(...)`. It reads `fonts.*` /
# `colors.*` on every call, so it always reflects the current font and palette settings.


def translation_text_style(size: int) -> str:
    """Inline style for the English translation at `size` px (used by TranslationPanel)."""
    return (
        f"font-family: {fonts.TRANSLATION_FONT};"
        f"font-size: {size}px;"
        f"color: {colors.TEXT_SECONDARY};"
    )
