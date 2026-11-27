"""Settings > Learning: Chinese reading aids, vocabulary detail and local speech."""

from __future__ import annotations

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.i18n import t
from src.models.settings import SettingsStore
from src.theme.colors import TONE_COLORS, TEXT_SECONDARY
from src.ui.settings.page import SettingsPage


class LearningPage(SettingsPage):
    """The "Learning" category: annotations, study detail and voice."""

    # English title; translated by the settings window when added to the category list.
    TITLE = "Learning"

    def __init__(self, store: SettingsStore):
        super().__init__(store, self.TITLE, "Choose the reading aids, study detail and voice used by the HUD.")

        # ---- reading aids --------------------------------------------------------------------
        self.section("Annotations")
        self.toggle(
            "show_pronunciation",
            "Show pinyin above the dialogue",
            "Click a pinyin label to hear that word; click a known Chinese word to open its entry.",
        )
        self.toggle("show_translation", "Show the translation")
        self.toggle(
            "vocabulary_highlighting",
            "Highlight Genshin terms",
            "Underlines names, places and game terms; click one for its entry.",
        )
        self.toggle(
            "vocabulary_show_details",
            "Show extra dictionary meanings",
            "Adds less common meanings beneath each known word in Vocabulary and Breakdown.",
        )
        self.toggle(
            "show_grammar_notes",
            "Show grammar notes in Breakdown",
            "Keeps the sentence patterns and examples available when you want a deeper explanation.",
        )
        self.toggle(
            "tone_coloring",
            "Colour pinyin by tone",
            "Each syllable gets its own tone colour. Hover over pinyin to see the tone number and pitch shape.",
        )
        self.add_row(self.tone_guide(), "One fixed colour per Mandarin tone: level, rising, dipping, falling, then neutral.")

        # ---- local speech -------------------------------------------------------------------
        self.section("Voice")
        self.add_row(
            QLabel(t("Speech uses the same language as the translated dialogue.")),
            "English uses the compact Supertonic 3 voice; Chinese uses AISHELL-3. Auto matches known Genshin character names and uses a female voice when it cannot identify the speaker. You can override the voice below.",
        )
        self.choice(
            "tts_voice_gender",
            "Voice gender",
            [("auto", "Match speaker"), ("female", "Female voice"), ("male", "Male voice")],
            "Auto uses a gender-matched style for known character names. Unknown speakers default to Female; choose Female or Male to override.",
        )
        self.toggle(
            "tts_autoplay",
            "Auto-play pronunciation",
            "Reads each new line aloud once the on-screen text stops changing.",
        )
        self.toggle(
            "tts_read_original",
            "Read the original game dialogue",
            "Listen and Auto-play use the game's language instead of the selected translation.",
        )
        self.slider(
            "tts_speed",
            "Speaking speed",
            50,
            150,
            unit="%",
            hint="100% is the voice model's natural pace. Lower is slower and clearer.",
        )

    @staticmethod
    def tone_guide() -> QWidget:
        """A small visual key that connects each pinyin colour to its pitch shape."""
        entries = (
            ("1", "mā", "55  →", "Tone 1 · high and level (55)"),
            ("2", "má", "35  ↗", "Tone 2 · rising (35)"),
            ("3", "mǎ", "214  ↘↗", "Tone 3 · low, then rising (214)"),
            ("4", "mà", "51  ↘", "Tone 4 · sharp fall (51)"),
            ("5", "ma", "light  ·", "Neutral tone · light and unstressed"),
        )
        guide = QWidget()
        layout = QVBoxLayout(guide)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        for tone, syllable, contour, description in entries:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            sample = QLabel(syllable)
            sample.setMinimumWidth(36)
            sample.setStyleSheet(f"color: {TONE_COLORS[tone]}; font-weight: 700;")
            pitch = QLabel(contour)
            pitch.setMinimumWidth(68)
            pitch.setStyleSheet(f"color: {TONE_COLORS[tone]}; font-weight: 600;")
            note = QLabel(t(description))
            note.setStyleSheet(f"color: {TEXT_SECONDARY};")
            row.addWidget(sample)
            row.addWidget(pitch)
            row.addWidget(note, 1)
            layout.addLayout(row)
        return guide
