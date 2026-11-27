"""Translate dialogue with llama.cpp (Gemma 4 E2B GGUF). Marian stays the default."""

from __future__ import annotations

import re
import threading
from dataclasses import replace
from pathlib import Path

from src.capture.languages import get_language
from src.log import log
from src.models.settings import AppSettings
from src.paths import DEFAULT_LLAMA_MODEL
from src.services.translation.cache import CacheKey, TranslationCache
from src.services.translation.config import TranslationConfig
from src.services.translation.service import (
    ModelUnavailable,
    SIMPLIFIED_SOURCES,
    Translation,
    chinese_punctuation,
    to_script,
)
from src.services.translation.terms import get_glossary
from src.services.translation.terms.glossary import normalize_mt_chinese, synchronize_translation

_PREPARE_HINT = (
    "Install the llama extra (uv sync --extra llama), place a Gemma 4 E2B GGUF at "
    f"{DEFAULT_LLAMA_MODEL}, or set another path in Settings > Languages."
)


def resolve_llama_model_path(settings: AppSettings) -> Path:
    raw = (settings.llama_model_path or "").strip()
    return Path(raw).expanduser() if raw else DEFAULT_LLAMA_MODEL


class LlamaTranslationService:
    """`TranslationService`-compatible API backed by llama.cpp."""

    def __init__(self, config: TranslationConfig, settings: AppSettings) -> None:
        self.config = config
        self.settings = settings
        self.beam_size = config.beam_size  # Marian only; kept for API compatibility
        self.cache = TranslationCache(config.cache_size)
        self.lock = threading.Lock()
        self.model_runs = 0
        self.glossary = get_glossary()
        self._test_mode = False
        self.llm = None
        self._model_path: Path | None = None

    @classmethod
    def from_config(cls, config: TranslationConfig, **kwargs) -> LlamaTranslationService:
        settings = kwargs.get("settings") or AppSettings()
        return cls(config, settings)

    def warmup(self) -> None:
        """Load the GGUF into memory (called from the translation worker thread)."""
        path = resolve_llama_model_path(self.settings)
        if not path.is_file():
            raise ModelUnavailable(
                f"No llama.cpp model at {path}. {_PREPARE_HINT}"
            )
        try:
            from llama_cpp import Llama
        except ImportError as error:
            raise ModelUnavailable(
                "llama-cpp-python is not installed. Run: uv sync --extra llama"
            ) from error
        with self.lock:
            if self.llm is not None and self._model_path == path:
                return
            if self.llm is not None:
                del self.llm
                self.llm = None
            log("translation", f"loading llama.cpp model from {path}")
            self.llm = Llama(
                model_path=str(path),
                n_ctx=self.settings.llama_n_ctx,
                n_threads=self.settings.llama_n_threads,
                n_gpu_layers=self.settings.llama_n_gpu_layers,
                verbose=False,
            )
            self._model_path = path

    def load_pair(self, pair: str) -> None:
        """Worker compatibility: Marian warms `en-zh`; llama loads the GGUF once."""
        del pair
        self.warmup()

    def translate(
        self,
        text: str,
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> str:
        return self.translate_batch([text], source_language, traditional_chinese, target_language)[0]

    def translate_batch(
        self,
        texts: list[str],
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> list[str]:
        results = self.translate_batch_detailed(texts, source_language, traditional_chinese, target_language)
        return [result.text for result in results]

    def translate_detailed(
        self,
        text: str,
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> Translation:
        return self.translate_batch_detailed([text], source_language, traditional_chinese, target_language)[0]

    def translate_batch_detailed(
        self,
        texts: list[str],
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> list[Translation]:
        source_spec = get_language(source_language)
        target_spec = get_language(target_language)
        chinese_target = target_spec.chinese
        effective_target = (
            "zh-Hant" if chinese_target and (traditional_chinese or target_language == "zh-Hant")
            else "zh-Hans" if chinese_target
            else target_language
        )
        results: list[Translation | None] = [None] * len(texts)
        wanted: dict[str, list[int]] = {}
        for index, raw in enumerate(texts):
            text = " ".join(raw.split())
            if not text:
                results[index] = Translation("")
            elif source_spec.chinese and chinese_target:
                converted = to_script(
                    text,
                    effective_target == "zh-Hant",
                    source_language not in SIMPLIFIED_SOURCES,
                )
                results[index] = Translation(converted)
            elif source_language == effective_target:
                results[index] = Translation(text)
            else:
                direct = self.glossary.lookup(text, source_language) if chinese_target else None
                if direct is not None:
                    finished = to_script(direct, effective_target == "zh-Hant")
                    self.cache.put(
                        CacheKey(source_language, effective_target, text, traditional_chinese), finished
                    )
                    results[index] = Translation(finished)
                    continue
                cached = self.cache.get(CacheKey(source_language, effective_target, text, traditional_chinese))
                if cached is not None:
                    results[index] = Translation(cached, cached=True)
                else:
                    wanted.setdefault(text, []).append(index)

        if wanted:
            if self.llm is None:
                self.warmup()
            originals = list(wanted)
            for text, translation in zip(
                originals,
                self._run_texts(originals, source_language, traditional_chinese, effective_target),
            ):
                if translation.ok:
                    self.cache.put(
                        CacheKey(source_language, effective_target, text, traditional_chinese),
                        translation.text,
                    )
                for index in wanted[text]:
                    results[index] = translation
        return [result for result in results if result is not None]

    def _run_texts(
        self, texts: list[str], source_language: str, traditional: bool, target_language: str
    ) -> list[Translation]:
        outcomes: list[Translation] = []
        for text in texts:
            try:
                finished = self._translate_one(text, source_language, traditional, target_language)
                outcomes.append(Translation(finished))
            except Exception as error:
                message = str(error) or type(error).__name__
                outcomes.append(Translation(text, error=message))
        return outcomes

    def _translate_one(
        self, text: str, source_language: str, traditional: bool, target_language: str
    ) -> str:
        source = get_language(source_language)
        target = get_language(target_language)
        chinese_target = target.chinese
        script = (
            "Traditional Chinese" if target_language == "zh-Hant" or traditional else "Simplified Chinese"
        ) if chinese_target else target.name
        hits = self.glossary.find(text, source_language) if chinese_target else []
        seen_terms: dict[str, str] = {}
        for hit in hits:
            seen_terms.setdefault(hit.source, to_script(hit.chinese, traditional))
        glossary_hint = ""
        if seen_terms:
            pairs_str = "; ".join(f"{src} = {zh}" for src, zh in seen_terms.items())
            glossary_hint = f"\nOfficial terms: {pairs_str}"
        system = (
            f"Translate Genshin Impact NPC dialogue from {source.name} into natural {script}. "
            + ("Keep official Chinese names for cities, regions, items, and characters. " if chinese_target else "")
            + "Reply with only the translation — no quotes, labels, or explanation."
        )
        user = f"Game language: {source.name}{glossary_hint}\n\n{text}"
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        with self.lock:
            assert self.llm is not None
            self.model_runs += 1
            response = self.llm.create_chat_completion(
                messages=messages,
                max_tokens=self.config.max_decoding_length,
                temperature=0.2,
                top_p=0.9,
                stop=["<end_of_turn>", "<eos>", "</s>"],
            )
        choice = response["choices"][0]["message"]["content"]
        if response["choices"][0].get("finish_reason") == "length":
            log("translation", "llama reply hit the token limit; the translation may be cut off")
        cleaned = _clean_model_reply(choice)
        if not chinese_target:
            return cleaned
        finished = synchronize_translation(self.glossary, text, normalize_mt_chinese(cleaned), source_language)
        finished = chinese_punctuation(finished)
        return to_script(finished, target_language == "zh-Hant" or traditional)

    def apply_settings(self, settings: AppSettings) -> None:
        """Drop the loaded model when path or llama options change."""
        path = resolve_llama_model_path(settings)
        if (
            settings.translation_backend != "llama"
            or path != self._model_path
            or settings.llama_n_ctx != self.settings.llama_n_ctx
            or settings.llama_n_threads != self.settings.llama_n_threads
            or settings.llama_n_gpu_layers != self.settings.llama_n_gpu_layers
        ):
            with self.lock:
                self.llm = None
                self._model_path = None
        self.settings = settings
        self.config = replace(self.config, beam_size=settings.translation_beam_size)


def _clean_model_reply(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^.*?</think>\s*", "", text, flags=re.DOTALL)
    for marker in ("Translation:", "译文：", "中文："):
        if text.startswith(marker):
            text = text[len(marker) :].strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'「」":
        text = text[1:-1].strip()
    return text
