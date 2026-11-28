"""Settings > Languages: the HUD's interface language, the game's language, and translation.

Three separate concerns live here:

* Interface: `ui_language`, the language of the HUD and settings window themselves. Its options
  are the languages that have a translation catalogue in `src/i18n`. Changing it makes the
  settings window rebuild all of its pages (see `SettingsWindow.rebuild_for_language`).
* Game language: `source_language`, what the game is played in. It decides which OCR model
  reads the screen (`src/capture/languages.py`) and what the translation starts from.
* Translation: dialogue can be translated into another supported language, offline
  (`src/services/translation`). Here the target language and engine are selected.

All of them are fields of `AppSettings` (`src/models/settings.py`).
"""

from __future__ import annotations

import sys
import threading

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QLabel

from src.capture.languages import choices
from src.i18n import LANGUAGES as LANGUAGES_UI, t
from src.models.settings import SettingsStore
from src.paths import DEFAULT_LLAMA_MODEL
from src.ui.settings.page import SettingsPage

# Translation quality, as (beam width, English label). A wider search is slower but more careful.
QUALITY = [
    (1, "Fast"),
    (2, "Balanced"),
    (4, "Careful"),
]

TRANSLATION_BACKENDS = [
    ("marian", "Opus-MT Marian (default)"),
    ("llama", "llama.cpp — Gemma 4 E2B"),
]

TRANSLATION_DEVICES = [("cpu", "CPU")]
if sys.platform == "darwin":
    TRANSLATION_DEVICES.append(("mps", "MPS (Apple Silicon)"))
elif sys.platform == "win32":
    TRANSLATION_DEVICES.append(("cuda", "CUDA (NVIDIA GPU)"))

TRANSLATION_DEVICE_HINT = (
    "MPS is experimental on Apple Silicon. This only affects Marian; llama.cpp uses GPU layers below."
    if sys.platform == "darwin"
    else "CUDA needs a compatible NVIDIA driver and CTranslate2 build. This only affects Marian; llama.cpp uses GPU layers below."
)


class ModelDownloadSignals(QObject):
    """Deliver background model-download status updates to the settings UI safely."""

    status = pyqtSignal(str)


class LanguagesPage(SettingsPage):
    """The "Languages" category: HUD language, game language and translation."""

    # English title; translated by the settings window when added to the category list.
    TITLE = "Languages"

    def __init__(self, store: SettingsStore):
        super().__init__(store, self.TITLE, "What the game speaks and what you read.")
        self.section("Interface")
        self.choice(
            "ui_language",
            "HUD language",
            LANGUAGES_UI,
            "Language of the HUD and this settings window. The game language is below.",
        )

        self.section("Game")
        # Chinese first, the language the app is built around. Names are written in their own
        # language so anyone can find theirs. It can also be changed from the HUD (the language
        # button in the speaker row).
        self.choice(
            "source_language",
            "Game language",
            choices(),
            "The language of the game's text. It decides which OCR model reads the screen.",
        )

        self.section("Translation")
        self.toggle(
            "translation_enabled",
            "Translate dialogue",
            "Works offline. Choose the output language below.",
        )
        # Keep translation output to the two languages this app currently focuses on.
        # Simplified/Traditional Chinese is controlled by the toggle below.
        target_choices = [("zh-Hans", "简体中文"), ("en", "English")]
        self.choice(
            "translation_target_language",
            "Translation language",
            target_choices,
            "Translations can be shown in English or Chinese. The game can still be read in any supported language.",
        )
        self.toggle(
            "translation_traditional",
            "Write Chinese translations in Traditional Chinese",
            "Only used when the translation language is Chinese.",
        )
        self.choice(
            "translation_backend",
            "Translation engine",
            TRANSLATION_BACKENDS,
            "Marian is the default. llama.cpp needs: uv sync --extra llama, then a Gemma 4 E2B GGUF.",
        )
        self.choice(
            "translation_device",
            "Marian device",
            TRANSLATION_DEVICES,
            TRANSLATION_DEVICE_HINT,
        )
        self.choice(
            "translation_beam_size",
            "Marian quality",
            QUALITY,
            "Only used by Opus-MT Marian. Careful is slower but more accurate.",
        )
        self.text_line(
            "llama_model_path",
            "llama.cpp GGUF path",
            "Empty uses the default model path shown here. Download e.g. gemma-4-E2B-it Q4_K_M.",
            placeholder=str(DEFAULT_LLAMA_MODEL),
        )
        self.slider(
            "llama_n_gpu_layers",
            "llama.cpp GPU layers",
            0,
            99,
            hint="0 = CPU only. Raise on Apple Silicon / CUDA builds of llama-cpp-python.",
        )

        self.section("Offline models")
        self.download_signals = ModelDownloadSignals(self)
        self.download_status = QLabel(t("Models are stored on your device and are not included with the app."))
        self.download_status.setObjectName("hint")
        self.download_status.setWordWrap(True)
        self.download_signals.status.connect(self.set_download_status)
        self.download_button = self.button(
            "Download selected models",
            self.download_selected_models,
            "Download the selected translation and voice files now so first use does not have to fetch them.",
        )
        self.add_row(self.download_status)

    def set_download_status(self, message: str) -> None:
        self.download_status.setText(t(message))
        self.download_button.setEnabled(message != "Preparing selected models…")
        self.download_button.setText(
            t("Downloading models…") if message == "Preparing selected models…" else t("Download selected models")
        )

    def download_selected_models(self) -> None:
        """Download the selected Marian route and voice without blocking the settings window."""
        if hasattr(self, "download_thread") and self.download_thread.is_alive():
            return

        settings = self.store.current
        voice_language = (
            settings.source_language
            if settings.tts_read_original or not settings.translation_enabled
            else settings.translation_target_language
        )
        self.download_button.setEnabled(False)
        self.download_button.setText(t("Downloading models…"))
        self.download_status.setText(t("Preparing selected models…"))

        def prepare() -> None:
            failures: list[str] = []

            def finished(error: str | None) -> None:
                if error:
                    failures.append(error)

            try:
                from src.services.speech import prefetch_model_async

                speech_thread = prefetch_model_async(voice_language, finished)
                translation_thread = None
                if settings.translation_enabled and settings.translation_backend == "marian":
                    from src.services.translation.pairs import prefetch_translation_route

                    translation_thread = prefetch_translation_route(
                        settings.source_language,
                        settings.translation_target_language,
                        finished,
                    )

                for worker in (speech_thread, translation_thread):
                    if worker is not None:
                        worker.join()
            except Exception as error:
                failures.append(str(error))

            if failures:
                message = "Some models could not be downloaded. Check your connection and try again."
            elif settings.translation_enabled and settings.translation_backend == "llama":
                message = "Voice model is ready. Choose a local GGUF file for llama.cpp translation."
            else:
                message = "Selected model files are downloaded."
            self.download_signals.status.emit(message)

        self.download_signals.status.emit("Preparing selected models…")
        self.download_thread = threading.Thread(target=prepare, name="selected-model-download", daemon=True)
        self.download_thread.start()
