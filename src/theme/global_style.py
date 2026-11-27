"""App-wide rules: base font and colour, tooltips, slim scrollbars.

Applied once to the whole QApplication in src/app.py. The HUD and settings window layer their
own, more specific stylesheets on top (src/theme/hud_style.py, src/theme/settings_style.py).
"""

from __future__ import annotations

from src.theme import colors
from src.theme.fonts import UI_FONT


def global_stylesheet() -> str:
    """Build the application stylesheet from the current palette.

    Note: the doubled braces `{{ }}` are literal QSS braces inside the f-string.
    """
    # - QWidget: default font and text colour for everything.
    # - QToolTip: dark rounded tooltips matching the cards (Qt's default is a pale box).
    # - Vertical scrollbars: a thin 8px track with no arrow buttons (add-line / sub-line
    #   height 0 removes them), in the spirit of macOS overlay scrollbars.
    # - Horizontal scrollbars: height 0, i.e. never shown anywhere in the app.
    return f"""
    QWidget {{
        font-family: {UI_FONT};
        color: {colors.TEXT_PRIMARY};
    }}
    QToolTip {{
        background-color: {colors.BG_ELEVATED};
        color: {colors.TEXT_PRIMARY};
        border: 1px solid {colors.BORDER};
        border-radius: 6px;
        padding: 6px 10px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 4px 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {colors.BORDER};
        border-radius: 4px;
        min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}
    QScrollBar:horizontal {{
        height: 0;
    }}
    """
