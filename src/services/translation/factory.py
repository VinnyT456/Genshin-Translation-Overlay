"""Pick Marian (default) or llama.cpp from `AppSettings`."""

from __future__ import annotations

from src.models.settings import AppSettings
from src.services.translation.config import TranslationConfig
from src.services.translation.service import TranslationService


def build_translation_service(
    settings: AppSettings, config: TranslationConfig | None = None
) -> TranslationService:
    """Return the active translation engine for these settings."""
    config = config or TranslationConfig.from_settings(settings)
    if settings.translation_backend == "llama":
        from src.services.translation.llama_service import LlamaTranslationService

        return LlamaTranslationService(config, settings)
    return TranslationService.from_config(config)


def engine_settings_key(settings: AppSettings) -> tuple:
    """Values that require reloading the translation engine when they change."""
    return (
        settings.translation_backend,
        settings.translation_device if settings.translation_backend == "marian" else None,
        settings.llama_model_path,
        settings.llama_n_ctx,
        settings.llama_n_threads,
        settings.llama_n_gpu_layers,
    )
