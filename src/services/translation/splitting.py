"""Cut long text into pieces the translation model can take, without losing any of it.

The model reads a limited number of tokens at a time. A long NPC speech would otherwise be
cut off silently, which is the worst outcome for someone studying a language. So text over
the limit is split at sentence ends first, then at commas, and only as a last resort in the
middle of a clause. Each piece is translated separately and the results are joined.

`split_text` knows nothing about the model: the caller passes in a function that counts
tokens, which keeps this module simple to test.
"""

from __future__ import annotations

import re
from collections.abc import Callable

# Split after sentence-ending punctuation: full stops, question and exclamation marks and
# ellipses, in their Latin and Chinese/Japanese forms. The punctuation stays with the sentence
# it ends. Thai has no such marks, so it falls through to `hard_split`.
SENTENCE_END = re.compile(r"(?<=[。！？!?….])\s*|(?<=[。！？])")
# Weaker breaks, used when one sentence is still too long.
CLAUSE_BREAK = re.compile(r"(?<=[，、；：,;:])\s*")
# Sentence boundaries for ordinary-length lines: Latin marks need a space after them (so "3.5"
# and "e.g." stay whole), Chinese/Japanese marks do not.
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?…])\s+|(?<=[。！？])\s*")
# Thai separates clauses with spaces instead of full stops, except before `ๆ` (repetition mark).
THAI_CLAUSE_SPACE = re.compile(r"\s+(?!ๆ)")
THAI_SCRIPT = re.compile(r"[\u0e00-\u0e7f]")


def split_sentences(text: str, source_language: str = "") -> list[str]:
    """`text` as separate sentences, in order. A line with one sentence comes back whole.

    The model must get one sentence at a time: given "Welcome. How can I help you?" in one go,
    Marian often translates the first sentence and silently drops the rest. Long unpunctuated
    Thai lines are packed by clause spaces for the same reason.
    """
    stripped = text.strip()
    if not stripped:
        return []
    parts = [part for part in SENTENCE_BOUNDARY.split(stripped) if part and part.strip()]
    if len(parts) <= 1 and (source_language == "th" or THAI_SCRIPT.search(stripped)) and len(stripped) > 75:
        clauses = [c.strip() for c in THAI_CLAUSE_SPACE.split(stripped) if c.strip()]
        if len(clauses) > 1:
            return pack(clauses, len, 75, " ")
    return parts or [stripped]


def split_pieces(text: str, pattern: re.Pattern) -> list[str]:
    """`text` cut after every match of `pattern`, with empty pieces dropped."""
    return [piece for piece in pattern.split(text) if piece and piece.strip()]


def pack(pieces: list[str], count: Callable[[str], int], limit: int, joiner: str) -> list[str]:
    """Join neighbouring pieces into chunks that each stay under `limit` tokens."""
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current}{joiner}{piece}" if current else piece
        if current and count(candidate) > limit:
            chunks.append(current)
            current = piece
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def hard_split(text: str, count: Callable[[str], int], limit: int) -> list[str]:
    """Last resort for a clause that is still too long: cut it by words, or by characters."""
    words = text.split(" ")
    if len(words) > 1:
        return pack(words, count, limit, " ")
    # No spaces (Chinese, Japanese, Thai): halve it until the pieces fit.
    if count(text) <= limit or len(text) < 2:
        return [text]
    middle = len(text) // 2
    return hard_split(text[:middle], count, limit) + hard_split(text[middle:], count, limit)


def split_text(text: str, count: Callable[[str], int], limit: int) -> list[str]:
    """Pieces of `text` of at most `limit` tokens each, in order. Short text comes back whole."""
    text = text.strip()
    if not text:
        return []
    if count(text) <= limit:
        return [text]

    chunks: list[str] = []
    for sentence in split_pieces(text, SENTENCE_END):
        if count(sentence) <= limit:
            chunks.append(sentence)
            continue
        for clause in split_pieces(sentence, CLAUSE_BREAK):
            chunks.extend(hard_split(clause, count, limit) if count(clause) > limit else [clause])

    # Neighbouring short sentences go back together, so the model keeps their context and
    # does not run once per sentence.
    return pack(chunks, count, limit, " ")
