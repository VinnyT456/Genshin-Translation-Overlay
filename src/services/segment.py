"""Split Chinese text into words (jieba) and add tone pinyin (pypinyin)."""

from __future__ import annotations

import logging
import re
import warnings
from functools import lru_cache

# CJK Unified Ideographs: the common Chinese characters.
HANZI = re.compile(r"[\u4e00-\u9fff]")


@lru_cache(maxsize=1)
def load_jieba():
    """The jieba segmenter, imported on first use (it is slow to import). None if missing."""
    try:
        with warnings.catch_warnings():
            # jieba's source trips Python's invalid-escape warnings; they are harmless.
            warnings.simplefilter("ignore", SyntaxWarning)
            import jieba
    except ImportError:
        return None
    jieba.setLogLevel(logging.ERROR)  # silence "Building prefix dict..." messages
    return jieba


def has_hanzi(text: str) -> bool:
    return bool(HANZI.search(text))


def words(text: str) -> list[str]:
    """Segment text into words. Four-character set phrases are split 2+2, so the pinyin above
    them stays short enough to read."""
    jieba = load_jieba()
    pieces = jieba.lcut(text) if jieba else list(text)  # without jieba: one character each
    result = []
    for piece in pieces:
        if len(piece) == 4 and has_hanzi(piece):
            result.extend((piece[:2], piece[2:]))
        else:
            result.append(piece)
    return result


def pinyin_of(word: str) -> str:
    """Tone pinyin for one word, e.g. 'láidào'. Empty when the word has no Chinese characters."""
    return "".join(pinyin_syllables(word))


@lru_cache(maxsize=4096)
def pinyin_syllables(word: str) -> tuple[str, ...]:
    """Tone-marked pinyin split into syllables, e.g. ('lái', 'dào')."""
    if not has_hanzi(word):
        return ()
    try:
        from pypinyin import Style, lazy_pinyin
    except ImportError:
        return ()
    return tuple(lazy_pinyin(word, style=Style.TONE, errors="ignore"))


def word_pinyin(text: str) -> str:
    """Tone pinyin grouped by word, e.g. 'huānyíng láidào Líyuè'."""
    return " ".join(p for p in (pinyin_of(word) for word in words(text)) if p)
