"""Who is talking: the NPC's name in the speaker row of the HUD.

Shown at the left of the speaker row in `OverlayWindow` (src/ui/overlay/window.py), which also
uses it as a drag handle for moving the HUD, and in the settings window's live preview.
Colours and sizes come from the `QLabel#speakerName` / `#speakerDetail` stylesheet rules
(src/theme/hud_style.py and, for the preview, src/theme/settings_style.py).
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from src.models.dialogue import SpeakerInfo


class SpeakerCard(QWidget):
    """Who is talking: the Chinese name when we have one, otherwise the OCR name.

    For a Chinese game: 派蒙   pài méng
    For a translated name: 派蒙 only (the original game-language name is not shown)
    """

    def __init__(self, parent=None):
        """Build the empty name + detail row; `set_speaker` fills it in."""
        super().__init__(parent)
        self.name_label = QLabel()
        self.name_label.setObjectName("speakerName")
        self.detail = QLabel()
        self.detail.setObjectName("speakerDetail")
        # "Ignored" horizontally: the detail text may be squeezed (and clipped) instead of
        # forcing the speaker row, and with it the whole HUD, to grow wider.
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        # Baseline alignment lines up the bottoms of the letters, even though the name is in
        # a bigger font than the detail text.
        lay.addWidget(self.name_label, 0, Qt.AlignmentFlag.AlignBaseline)
        lay.addWidget(self.detail, 1, Qt.AlignmentFlag.AlignBaseline)

    def set_speaker(self, speaker: SpeakerInfo) -> None:
        """Show the translated Chinese name alone when we have it; otherwise the OCR name + pinyin."""
        if speaker.name_localized:
            # Show pinyin for a localized Chinese name; other scripts have no pinyin detail.
            self.name_label.setText(speaker.name_localized)
            self.detail.setText(speaker.pronunciation_localized or "")
        else:
            self.name_label.setText(speaker.name_original)
            self.detail.setText(speaker.pronunciation or "")
