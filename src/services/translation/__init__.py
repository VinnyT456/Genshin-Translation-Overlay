"""Offline translation of the game's dialogue between supported languages.

    config.py     paths, language codes and engine settings
    pairs.py      Opus-MT pair setup, cache and eviction
    splitting.py  cutting long text into sentences so nothing is dropped
    cache.py      remembers finished translations
    service.py    the Opus-MT models (CTranslate2) behind `TranslationService`
    worker.py     the background thread the HUD talks to (`TranslationWorker`)
    terms/        Genshin name glossary (`data/genshin_terms.json` + wiki fallback)

This file imports nothing, so importing the package never loads the model or its libraries.
"""
