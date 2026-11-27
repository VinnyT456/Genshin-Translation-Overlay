"""Word meanings from CC-CEDICT, a free Chinese-English dictionary.

The dictionary (~4 MB) is downloaded once into the cache folder and parsed in the background,
so the HUD works straight away and gains meanings a few seconds later.
"""

from __future__ import annotations

import gzip
import re
import threading
import urllib.request
from functools import lru_cache

from src.models.dialogue import VocabCategory, VocabularyEntry
from src.paths import CACHE_DIR

CEDICT_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"
CEDICT_PATH = CACHE_DIR / "cedict.txt.gz"

# One dictionary line: "traditional simplified [pin1 yin1] /meaning 1/meaning 2/"
CEDICT_LINE = re.compile(r"^(\S+) (\S+) \[([^\]]*)\] /(.*)/$")

# Definitions that are cross-references or grammar notes rather than meanings.
UNHELPFUL_DEFINITIONS = ("CL:", "variant of", "old variant", "see also", "see ", "abbr. for", "surname")

# Each vowel with tone marks 1-4, then the neutral (5th) tone.
TONE_MARKS = {
    "a": "āáǎàa",
    "e": "ēéěèe",
    "i": "īíǐìi",
    "o": "ōóǒòo",
    "u": "ūúǔùu",
    "ü": "ǖǘǚǜü",
}

# How many meanings sit on the short gloss line vs the longer detail line.
MAIN_MEANINGS = 2
EXTRA_MEANINGS = 6


def numbered_to_tones(syllables: str) -> str:
    """Convert CEDICT's numbered pinyin to tone marks: 'lu:3 xing2 zhe3' -> 'lǚxíngzhě'."""
    converted = []
    for syllable in syllables.lower().replace("u:", "ü").split():
        has_number = syllable[-1].isdigit()
        tone = int(syllable[-1]) if has_number else 5
        body = syllable[:-1] if has_number else syllable
        if 1 <= tone <= 4:
            # Standard rules for which vowel carries the mark: a or e if present, the o in
            # "ou", otherwise the last vowel.
            vowel = next((v for v in ("a", "e") if v in body), None)
            if vowel is None and "ou" in body:
                vowel = "o"
            if vowel is None:
                vowel = next((c for c in reversed(body) if c in TONE_MARKS), None)
            if vowel:
                body = body.replace(vowel, TONE_MARKS[vowel][tone - 1], 1)
        converted.append(body)
    return "".join(converted)


def download_dictionary() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # Download to a temporary name first, so a broken download never looks like a valid file.
    partial = CEDICT_PATH.with_suffix(".part")
    with urllib.request.urlopen(CEDICT_URL, timeout=30) as response, open(partial, "wb") as out:
        out.write(response.read())
    partial.replace(CEDICT_PATH)


def parse_dictionary() -> dict[str, tuple[str, list[str]]]:
    """{simplified or traditional word: (tone-marked pinyin, [meanings])}"""
    entries: dict[str, tuple[str, list[str]]] = {}
    with gzip.open(CEDICT_PATH, "rt", encoding="utf-8") as lines:
        for raw_line in lines:
            if raw_line.startswith("#"):  # header comments
                continue
            match = CEDICT_LINE.match(raw_line.rstrip("\n"))
            if not match:
                continue
            traditional, simplified, pinyin, definitions = match.groups()
            meanings = [
                d for d in definitions.split("/") if d and not d.startswith(UNHELPFUL_DEFINITIONS)
            ]
            if not meanings:
                continue
            if simplified in entries:
                # CC-CEDICT lists a word once per reading (e.g. 行 xíng / háng). Keep the first
                # reading's pinyin and add the other readings' meanings to the same entry.
                entries[simplified][1].extend(meanings)
            else:
                entries[simplified] = (numbered_to_tones(pinyin), meanings)
            # Traditional spelling shares the same entry, so Traditional Chinese text finds its
            # words too. A spelling that is already a word in its own right is left alone.
            if traditional != simplified:
                entries.setdefault(traditional, entries[simplified])
    return entries


class Lexicon:
    """Word lookup. Safe to use from any thread; empty until `load_async` finishes.

    `load_async` swaps `cedict` for the finished dictionary in one assignment, so a lookup on
    another thread sees either the empty dictionary or the whole one, never a half-built one.
    """

    def __init__(self) -> None:
        self.cedict: dict[str, tuple[str, list[str]]] = {}
        self.load_started = False
        self.error: str | None = None  # why loading failed, if it did

    def load_async(self, on_done=None) -> None:
        """Download (first time) and parse the dictionary on a background thread.

        `on_done()` runs on that background thread when finished, successfully or not.
        """
        if self.load_started:
            return
        self.load_started = True

        def work() -> None:
            try:
                if not CEDICT_PATH.exists():
                    download_dictionary()
                self.cedict = parse_dictionary()
            except Exception as exc:  # offline, disk full, bad file: the HUD works without meanings
                self.error = str(exc)
                # A damaged copy would fail the same way on every launch; remove it so the next
                # launch downloads a fresh one. (A failed download leaves nothing to remove.)
                CEDICT_PATH.unlink(missing_ok=True)
            if on_done:
                on_done()

        threading.Thread(target=work, name="lexicon-load", daemon=True).start()

    def lookup(self, word: str) -> VocabularyEntry | None:
        found = self.cedict.get(word)
        if found is None:
            return None
        pinyin, meanings = found
        primary = meanings[:MAIN_MEANINGS]
        extra = meanings[MAIN_MEANINGS : MAIN_MEANINGS + EXTRA_MEANINGS]
        return VocabularyEntry(
            surface=word,
            pronunciation=pinyin,
            meaning="; ".join(primary),
            # Further senses for the Vocabulary / Breakdown detail rows and the popup.
            definition="; ".join(extra) if extra else None,
            category=VocabCategory.ORDINARY,
        )

    def gloss(self, word: str) -> str:
        """The shortest useful English for a word, used for the word-by-word translation."""
        entry = self.lookup(word)
        if entry is None:
            return ""
        first_meaning = entry.meaning.split("; ")[0]
        without_notes = re.sub(r"\s*\(.*?\)", "", first_meaning).strip()  # drop "(literary)" etc.
        return without_notes or first_meaning


@lru_cache(maxsize=1)
def get_lexicon() -> Lexicon:
    """The one shared dictionary for the whole app."""
    return Lexicon()
