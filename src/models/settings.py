"""User preferences: their defaults and how they are saved.

QSettings stores preferences in the operating system's native location. Every UI part reads
them from one shared `SettingsStore` and subscribes to hear about changes.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

from PyQt6.QtCore import QSettings

from src.capture.languages import normalise
from src.models.dialogue import LearningMode

# QSettings location. Kept at the old project name so existing preferences carry over.
ORGANIZATION = "TeyvatLingua"
APPLICATION = "TeyvatLingua"

# Bump this when settings change shape. On the first launch after a bump, saved keys that no
# longer exist are deleted, and keys in RESET_ON_UPGRADE go back to their (new) default.
SETTINGS_REVISION = 20
# Revision 13 made the default text sizes smaller, so everyone's saved sizes go back to them.
# Revision 14 removed `target_language` (translation always goes into Chinese); its saved key
# is deleted because it is no longer a field.
RESET_ON_UPGRADE: frozenset[str] = frozenset(
    {"original_font_size", "pronunciation_font_size", "translation_font_size"}
)


@dataclass
class AppSettings:
    """Every preference with its default. Adding a field here is enough to have it saved."""

    # Languages
    ui_language: str = "en"
    source_language: str = "zh-Hans"  # the game's text language (see capture/languages.py)

    # Appearance
    background_opacity: float = 0.8
    accent_color: str = "#D9B97A"
    corner_radius: int = 14
    dialogue_font: str = "default"
    original_font_size: int = 19
    pronunciation_font_size: int = 12
    translation_font_size: int = 13
    show_brand: bool = False
    show_speaker: bool = True
    show_status_badge: bool = True

    # Learning
    learning_mode: LearningMode = LearningMode.GUIDED
    show_pronunciation: bool = True
    show_translation: bool = True
    vocabulary_highlighting: bool = True
    vocabulary_show_details: bool = True
    show_grammar_notes: bool = True
    tone_coloring: bool = False
    auto_reveal_seconds: int = 0  # 0 = never reveal the translation by itself
    # Voice. Speed is percent of the selected model's natural pace (100 = normal).
    tts_autoplay: bool = False  # read each new line aloud once it stops changing
    tts_speed: int = 90  # percent; sentences use this, single words a touch slower
    tts_voice_gender: str = "auto"  # auto | female | male; auto uses known Genshin speakers
    tts_read_original: bool = False  # speak the game language instead of the selected translation

    # Overlay behaviour
    hud_scale: int = 100  # percent
    hide_on_hover: bool = True
    hover_opacity: int = 0  # percent opacity while the mouse is over the HUD
    show_only_when_focused: bool = True
    click_through: bool = True
    locked: bool = False
    dock_offset_x: int = 0  # how far the user dragged the HUD from its docked spot
    dock_offset_y: int = 0

    # Capture
    ocr_confidence: int = 95  # percent; text recognised less confidently is dropped

    # Translation (offline; see services/translation)
    translation_enabled: bool = True
    translation_target_language: str = "zh-Hans"
    translation_traditional: bool = False  # write the translation in Traditional characters
    translation_backend: str = "marian"  # marian | llama
    translation_device: str = "cpu"  # cpu | mps | cuda (Marian only)
    translation_beam_size: int = 2  # Marian only: 1 = fastest, 4 = most careful
    llama_model_path: str = ""  # empty = DEFAULT_LLAMA_MODEL under Application Support
    llama_n_ctx: int = 4096
    llama_n_threads: int = 4
    llama_n_gpu_layers: int = 0  # >0 offloads to Metal/CUDA when llama.cpp supports it

    def save(self) -> None:
        stored = QSettings(ORGANIZATION, APPLICATION)
        for field in fields(self):
            value = getattr(self, field.name)
            # QSettings cannot store enums; save LearningMode as its string value.
            stored.setValue(field.name, value.value if isinstance(value, LearningMode) else value)
        stored.setValue("revision", SETTINGS_REVISION)

    @classmethod
    def load(cls) -> AppSettings:
        stored = QSettings(ORGANIZATION, APPLICATION)
        known = {field.name for field in fields(cls)}

        if int(stored.value("revision") or 0) < SETTINGS_REVISION:
            for key in stored.allKeys():
                if key not in known or key in RESET_ON_UPGRADE:
                    stored.remove(key)

        # QSettings hands back strings for most types; convert by the field's declared type.
        parsers = {
            "bool": lambda raw: raw if isinstance(raw, bool) else str(raw).lower() in ("true", "1", "yes"),
            "int": lambda raw: int(float(raw)),
            "float": float,
            "str": str,
            "LearningMode": lambda raw: LearningMode(str(raw)),
        }
        values = {}
        for field in fields(cls):
            raw = stored.value(field.name)
            if raw is None:
                continue  # never saved: keep the default
            try:
                values[field.name] = parsers[field.type](raw)
            except (ValueError, KeyError):
                continue  # corrupt value: keep the default
        # Older versions called simplified Chinese "zh-CN"; the OCR models are keyed "zh-Hans".
        if "source_language" in values:
            values["source_language"] = normalise(values["source_language"])
        if "translation_target_language" in values:
            target = normalise(values["translation_target_language"])
            if target == "zh-Hant":
                values["translation_target_language"] = "zh-Hans"
                values["translation_traditional"] = True
            elif target not in {"zh-Hans", "en"}:
                values["translation_target_language"] = "zh-Hans"
        # This release keeps Guided as the only selectable mode. Old saved modes migrate to it.
        values["learning_mode"] = LearningMode.GUIDED
        if values.get("tts_voice_gender") not in {None, "auto", "female", "male"}:
            values["tts_voice_gender"] = "auto"
        return cls(**values)


class SettingsStore:
    """The one shared, mutable copy of the settings. Changes are saved and announced."""

    def __init__(self) -> None:
        self.current = AppSettings.load()
        self.listeners: list = []

    def subscribe(self, callback) -> None:
        """`callback(settings)` runs after every change."""
        self.listeners.append(callback)

    def notify(self) -> None:
        for callback in self.listeners:
            callback(self.current)

    def update(self, **changes) -> None:
        """Change one or more settings, e.g. `store.update(locked=True)`."""
        for key, value in changes.items():
            if hasattr(self.current, key):
                setattr(self.current, key, value)
        self.current.save()
        self.notify()

    def reset(self) -> None:
        """Restore every preference to its default."""
        self.current = AppSettings()
        self.current.save()
        self.notify()
