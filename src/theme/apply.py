"""Push user appearance and language settings into the module-level theme and strings.

Called by `OverlayWindow.refresh_all` (src/ui/overlay/window.py) whenever settings change,
before any widget restyles itself, so everything built afterwards sees the new values.
"""

from __future__ import annotations

from src.i18n import set_language
from src.models.settings import AppSettings
from src.theme.accents import apply_accent
from src.theme.fonts import set_dialogue_font


def apply_theme(settings: AppSettings) -> None:
    """Update interface language, accent colour and dialogue font from `settings`.

    This only changes module-level values (`src.i18n`, `src.theme.colors`,
    `src.theme.fonts`); it does not repaint anything. Callers restyle their widgets next.
    """
    set_language(settings.ui_language)
    apply_accent(settings.accent_color)
    set_dialogue_font(settings.dialogue_font)
