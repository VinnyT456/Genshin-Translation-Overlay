"""Settings > Capture: how strictly on-screen text is read.

The HUD captures the game window and runs OCR (text recognition) on the speaker name and the
dialogue line. This page exposes the confidence threshold used to decide which recognised
characters to trust. It edits the `ocr_confidence` field of `AppSettings`
(`src/models/settings.py`), stored as a whole-number percentage (default 95).
"""

from __future__ import annotations

from src.models.settings import SettingsStore
from src.ui.settings.page import SettingsPage


class CapturePage(SettingsPage):
    """The "Capture" category: OCR recognition settings."""

    # English title; translated by the settings window when added to the category list.
    TITLE = "Capture"

    def __init__(self, store: SettingsStore):
        super().__init__(store, self.TITLE, "Tune how dialogue is found and read from the game.")
        self.section("Recognition")
        # The spoken line must pass this threshold; a readable speaker is optional because
        # the name can be occluded while the subtitle remains clear.
        # Stored and shown as a whole-number percentage, limited to 70-99%.
        self.slider(
            "ocr_confidence",
            "Text recognition threshold",
            70,
            99,
            unit="%",
            hint="Characters read with less confidence are dropped. Lower for rarer glyphs, "
            "higher for cleaner lines.",
        )
