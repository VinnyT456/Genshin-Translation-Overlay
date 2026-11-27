"""Settings > Appearance: colours, typefaces, text sizes and which HUD elements are shown.

Edits these `AppSettings` fields (`src/models/settings.py`): `accent_color`,
`background_opacity`, `corner_radius`, `dialogue_font`, the three `*_font_size` fields, and the
`show_brand` / `show_speaker` / `show_status_badge` toggles. The available accent colours come
from `src/theme/accents.py` and the Chinese typefaces from `src/theme/fonts.py`.
"""

from __future__ import annotations

from src.models.settings import SettingsStore
from src.theme.accents import ACCENTS
from src.theme.fonts import DIALOGUE_FONTS
from src.ui.settings.page import SettingsPage


class AppearancePage(SettingsPage):
    """The "Appearance" category: look of the HUD and what it displays."""

    # English title; translated by the settings window when added to the category list.
    TITLE = "Appearance"

    def __init__(self, store: SettingsStore):
        super().__init__(store, self.TITLE, "Colour, type and what the HUD shows.")

        # ---- colours and shape ---------------------------------------------------------------
        self.section("Look")
        # ACCENTS maps key -> (name, hex), but swatches() wants (hex, name) pairs, hence the
        # swapped order in this list.
        self.swatches(
            "accent_color",
            "Accent",
            [(hex_color, name) for name, hex_color in ACCENTS.values()],
            "Speaker name, game terms and highlights. One per Genshin element.",
        )
        # background_opacity is a 0..1 float; scale=100 lets the slider edit it as 25-100%
        # (saved as 0.25-1.0). It never goes fully transparent.
        self.slider("background_opacity", "Background opacity", 25, 100, unit="%", scale=100)
        self.slider("corner_radius", "Corner radius", 6, 24, unit=" px")

        # ---- typography ----------------------------------------------------------------------
        self.section("Type")
        # DIALOGUE_FONTS maps key -> (display label, CSS font-family list). The setting stores
        # the key; the label is what appears in the drop-down.
        self.choice(
            "dialogue_font",
            "Chinese typeface",
            [(key, label) for key, (label, _) in DIALOGUE_FONTS.items()],
        )
        # One size per text layer of the HUD: the Chinese line, the pinyin above it, and the
        # translation below. These also drive the live preview in the settings window.
        self.slider("original_font_size", "Dialogue size", 16, 34, unit=" px")
        self.slider("pronunciation_font_size", "Pinyin size", 12, 20, unit=" px")
        self.slider("translation_font_size", "Translation size", 12, 24, unit=" px")

        # ---- optional HUD elements -----------------------------------------------------------
        self.section("Show")
        self.toggle("show_brand", "Genshin Dialogue Translator name in the title bar", "Only when the HUD is wide enough.")
        self.toggle("show_speaker", "Speaker name")
        self.toggle("show_status_badge", "Live / Waiting / Demo badge")
