"""A bounded in-memory memory of finished translations.

Dialogue repeats constantly (the same line reopened, the same NPC greeting, a line read twice
by OCR), and translating takes far longer than a dictionary lookup, so every finished
translation is kept and returned instantly the next time. The cache holds the most recently
used entries and forgets the oldest once it is full. It lives only in memory: there is no
database, and it starts empty each session.
"""

from __future__ import annotations

import threading
from typing import NamedTuple

from cachetools import LRUCache

DEFAULT_SIZE = 1000


class CacheKey(NamedTuple):
    """What identifies a translation. The same text from another language is a different entry."""

    source_language: str
    target_language: str
    text: str
    traditional_chinese: bool


class TranslationCache:
    """Thread-safe least-recently-used cache of `CacheKey` -> translated text."""

    def __init__(self, max_size: int = DEFAULT_SIZE) -> None:
        self.entries: LRUCache = LRUCache(maxsize=max(1, max_size))
        self.lock = threading.Lock()

    def get(self, key: CacheKey) -> str | None:
        """The remembered translation, or None. A hit makes the entry the newest."""
        with self.lock:
            return self.entries.get(key)

    def put(self, key: CacheKey, translation: str) -> None:
        """Remember a translation. Only successful translations belong here."""
        with self.lock:
            self.entries[key] = translation

    def clear(self) -> None:
        with self.lock:
            self.entries.clear()

    def __len__(self) -> int:
        with self.lock:
            return len(self.entries)
