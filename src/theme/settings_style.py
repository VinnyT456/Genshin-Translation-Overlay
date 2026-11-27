"""Stylesheet for the settings window.

Applied by `SettingsWindow` (src/ui/settings/window.py), which rebuilds it when the accent
colour changes. Like the HUD stylesheet, rules target widgets by object name (`#card`,
`#hint`, `#swatch`...), set by the settings pages under src/ui/settings/.
"""

from __future__ import annotations

from src.theme import colors
from src.theme.hud_style import icon_url


def settings_stylesheet() -> str:
    """Build the settings-window stylesheet from the current palette and accent."""
    accent = colors.ACCENT_GOLD
    # The checkbox tick is drawn in the darkest background colour so it stands out on the
    # accent-filled box; the chevron is the combo-box arrow. Both are cached SVG files.
    check = icon_url("check", colors.BG_MAIN)
    chevron = icon_url("chevron-down", colors.TEXT_SECONDARY)
    # Sections, in order: window and page text; cards and the live HUD preview card (which
    # mimics the HUD panel colour at full opacity); the left navigation list; checkboxes;
    # sliders; combo boxes; secondary / danger buttons; accent colour swatches.
    # `{{ }}` are literal QSS braces inside the f-string.
    #
    # Sizing notes:
    #   - Slider: the 4px groove is thinner than the 16px handle (12px + 2px border each
    #     side); the negative vertical margin lets the handle overhang the groove, and an
    #     8px radius (half of 16) makes it a circle.
    #   - Swatch: pinned to 28x28 with a 14px radius, so each colour button is a circle; the
    #     transparent 2px border becomes visible as a ring on hover / when selected.
    #   - Danger button: a fixed muted red, independent of the accent, for destructive actions
    #     such as "Reset all settings" (see `button(..., danger=True)` in src/ui/settings/page.py).
    return f"""
    QWidget#settingsRoot {{ background: {colors.BG_MAIN}; }}
    QScrollArea {{ background: transparent; border: none; }}
    QWidget#pageBody {{ background: transparent; }}

    QLabel {{ background: transparent; color: {colors.TEXT_PRIMARY}; font-size: 13px; }}
    QLabel#pageTitle {{ font-size: 22px; font-weight: 600; }}
    QLabel#pageSubtitle {{ color: {colors.TEXT_SECONDARY}; font-size: 13px; }}
    QLabel#sectionTitle {{
        color: {colors.TEXT_FAINT};
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#hint {{ color: {colors.TEXT_SECONDARY}; font-size: 12px; }}
    QLabel#value {{ color: {accent}; font-size: 12px; font-weight: 600; }}
    QLabel#previewTitle {{ color: {colors.TEXT_FAINT}; font-size: 11px; font-weight: 600; }}

    QFrame#card {{
        background: {colors.BG_ELEVATED};
        border: 1px solid {colors.HAIRLINE};
        border-radius: 12px;
    }}
    QFrame#card QLabel {{ background: transparent; }}
    QFrame#previewCard {{
        background: rgba(20, 26, 38, 255);
        border: 1px solid {colors.HAIRLINE_GOLD};
        border-radius: 12px;
    }}
    QFrame#previewCard QWidget {{ background: transparent; }}
    QFrame#previewCard QLabel#speakerName {{ color: {accent}; font-size: 16px; font-weight: 600; }}
    QFrame#previewCard QLabel#speakerDetail {{ color: {colors.TEXT_SECONDARY}; font-size: 12px; }}

    QListWidget#settingsNav {{
        background: transparent;
        border: none;
        outline: none;
    }}
    QListWidget#settingsNav::item {{
        padding: 9px 14px;
        margin: 1px 0;
        border-radius: 8px;
        color: {colors.TEXT_SECONDARY};
        font-size: 13px;
    }}
    QListWidget#settingsNav::item:hover {{ background: {colors.FILL_SUBTLE}; color: {colors.TEXT_PRIMARY}; }}
    QListWidget#settingsNav::item:selected {{
        background: {colors.FILL_SELECTED};
        color: {accent};
    }}
    QListWidget#settingsNav::item:focus {{
        background: {colors.FILL_HOVER};
        color: {colors.TEXT_PRIMARY};
    }}
    QListWidget#settingsNav::item:selected:focus {{ background: {colors.FILL_SELECTED}; color: {accent}; }}

    QScrollBar:vertical {{
        background: transparent;
        width: 9px;
        margin: 4px 0 4px 0;
        border: none;
    }}
    QScrollBar::handle:vertical {{
        background: {colors.BORDER};
        min-height: 34px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {colors.HAIRLINE_GOLD}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
        border: none;
        background: transparent;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 9px;
        margin: 0 4px 0 4px;
        border: none;
    }}
    QScrollBar::handle:horizontal {{
        background: {colors.BORDER};
        min-width: 34px;
        border-radius: 4px;
    }}
    QScrollBar::handle:horizontal:hover {{ background: {colors.HAIRLINE_GOLD}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0;
        border: none;
        background: transparent;
    }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

    QCheckBox {{ spacing: 10px; color: {colors.TEXT_PRIMARY}; font-size: 13px; background: transparent; }}
    QCheckBox::indicator {{
        width: 18px; height: 18px;
        border: 1px solid {colors.BORDER};
        border-radius: 5px;
        background: {colors.BG_SECONDARY};
    }}
    QCheckBox::indicator:hover {{ border-color: {accent}; }}
    QCheckBox::indicator:checked {{
        background: {accent};
        border-color: {accent};
        image: url({check});
    }}
    QCheckBox:focus {{ color: {accent}; border: none; outline: none; }}

    QSlider::groove:horizontal {{
        height: 4px;
        background: {colors.BG_SECONDARY};
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
    QSlider::handle:horizontal {{
        background: {colors.TEXT_PRIMARY};
        border: 2px solid {accent};
        width: 12px; height: 12px;
        margin: -7px 0;
        border-radius: 8px;
    }}
    QSlider:focus QSlider::handle:horizontal {{ border: 2px solid {colors.TEXT_PRIMARY}; }}

    QComboBox {{
        background: {colors.BG_SECONDARY};
        border: 1px solid {colors.BORDER};
        border-radius: 8px;
        padding: 6px 12px;
        min-height: 20px;
        color: {colors.TEXT_PRIMARY};
        font-size: 13px;
    }}
    QComboBox:hover {{ border-color: {colors.HAIRLINE_GOLD}; }}
    QComboBox:focus {{ border: 1px solid {colors.BORDER}; color: {accent}; }}
    QComboBox::drop-down {{ border: none; width: 26px; subcontrol-position: center right; }}
    QComboBox::down-arrow {{ image: url({chevron}); width: 12px; height: 12px; }}

    QPushButton#secondary {{
        background: {colors.FILL_SUBTLE};
        border: 1px solid {colors.BORDER};
        border-radius: 8px;
        padding: 7px 14px;
        color: {colors.TEXT_PRIMARY};
        font-size: 13px;
    }}
    QPushButton#secondary:hover {{ background: {colors.FILL_HOVER}; border-color: {colors.HAIRLINE_GOLD}; }}
    QPushButton#secondary:focus {{ background: {colors.FILL_HOVER}; border: 1px solid {colors.BORDER}; color: {accent}; }}
    QPushButton#danger {{
        background: rgba(214, 112, 112, 0.12);
        border: 1px solid rgba(214, 112, 112, 0.45);
        border-radius: 8px;
        padding: 7px 14px;
        color: #E8A0A0;
        font-size: 13px;
    }}
    QPushButton#danger:hover {{ background: rgba(214, 112, 112, 0.22); }}
    QPushButton#danger:focus {{ background: rgba(214, 112, 112, 0.22); border: 1px solid rgba(214, 112, 112, 0.45); }}

    QPushButton#swatch {{
        border: 2px solid transparent;
        border-radius: 14px;
        min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px;
    }}
    QPushButton#swatch:hover {{ border-color: {colors.HAIRLINE_GOLD}; }}
    QPushButton#swatch:checked {{ border-color: {colors.TEXT_PRIMARY}; }}
    """
