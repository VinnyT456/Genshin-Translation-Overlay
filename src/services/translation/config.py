"""Settings and constants for the offline translation service.

Translation turns the dialogue the OCR read (in whatever language the game is set to) into
Chinese, using Helsinki-NLP Opus-MT (Marian) bilingual models, run by CTranslate2. The device
is configurable; CPU uses INT8 weights, while GPU backends use automatic compute selection.
Each language pair is downloaded the first time it is needed and kept
under the app data folder; pairs unused for a month are deleted (see `pairs.py`).

What can be changed, and where:
    * `AppSettings.translation_enabled` / `translation_beam_size` - the Settings window
    * `TranslationConfig` - engine details (threads, length limit, cache size), set in code
      or built from the settings by `TranslationConfig.from_settings`
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from src.services.translation.pairs import PAIRS_DIR, ROUTES, supported_languages

# Re-export so callers that imported these from config keep working.
LANGUAGE_CODES = {language: language for language in supported_languages() if not language.startswith("zh")}
LANGUAGE_CODES["zh-Hans"] = "zh"
LANGUAGE_CODES["zh-Hant"] = "zh"

TARGET_LANGUAGE = "zh"

PREPARE_COMMAND = "uv run --no-dev --group models python scripts/prepare_translation_model.py"

# Default pair prepared by the setup script (English is the common case).
DEFAULT_PAIR = "en-zh"


@dataclass(frozen=True)
class TranslationConfig:
    """Everything the translation service needs to know. The defaults are the tuned ones."""

    pairs_dir: Path = PAIRS_DIR
    device: str = "cpu"
    compute_type: str = "int8"  # INT8 weights: about a quarter of the memory of float32
    # The game is running at the same time, so the engine is deliberately small: one
    # translation at a time, on two CPU threads.
    inter_threads: int = 1
    intra_threads: int = 2
    beam_size: int = 1  # 1 is fastest, 4 is the most careful
    max_decoding_length: int = 256  # tokens the model may write for one piece of text
    # Marian often drops the end of a long multi-sentence input, so lines over this size are cut
    # into sentences first (see splitting.py); short neighbours are packed back together.
    max_input_tokens: int = 64
    cache_size: int = 1000  # translations remembered in memory

    @classmethod
    def from_settings(cls, settings) -> TranslationConfig:
        """The default engine settings, with the user's choices from `AppSettings` applied."""
        device = getattr(settings, "translation_device", "cpu")
        if (sys.platform == "win32" and device == "mps") or (
            sys.platform == "darwin" and device == "cuda"
        ):
            device = "cpu"
        # CTranslate2 recommends automatic compute selection for GPU backends (FP16 on MPS).
        compute_type = "int8" if device == "cpu" else "auto"
        return cls(
            device=device,
            compute_type=compute_type,
            beam_size=settings.translation_beam_size,
        )


def model_problem(pairs_dir: Path = PAIRS_DIR) -> str | None:
    """Why translation cannot run yet, or None when at least the default pair is ready.

    Other pairs are downloaded on demand; English is prepared once by the setup script so the
    first launch has something to show.
    """
    from src.services.translation.pairs import pair_dir

    paths = pair_dir(DEFAULT_PAIR, pairs_dir)
    problem = paths.problem()
    if problem is None:
        return None
    # Soft: no pair yet is fine — the service will download on first use. Only report when the
    # folder exists but is broken.
    if paths.root.is_dir():
        return f"{problem} Rebuild it with: {PREPARE_COMMAND} --force"
    return None


def routes() -> dict[str, tuple[str, ...]]:
    return ROUTES
