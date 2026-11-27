"""Turn recognised dialogue text into the HUD's presentation model (`DialogueLine`)."""

from __future__ import annotations

import re

from src.capture.languages import DEFAULT_LANGUAGE, get_language, normalise
from src.models.dialogue import (
    AnnotatedToken,
    DialogueLine,
    SentenceSegment,
    SpeakerInfo,
    VocabCategory,
)
from src.services.grammar import find_grammar
from src.services.lexicon import Lexicon, get_lexicon
from src.services.segment import has_hanzi, pinyin_of, word_pinyin, words

# The vocabulary tab lists at most this many words per line.
MAX_VOCAB = 14

# Where an NPC's title starts after the name (cut off by `parse_speaker`). Chinese uses a
# space, enumeration comma (、), or bracket — e.g. "布兰琪「蒙德百货」售货员", "商家、商船…".
TITLE_START = re.compile(r"\s|、|，|,|(?=[「【(（])")
# Other languages: space is part of the name ("Hu Tao"), so only comma / · / dash / bracket.
TITLE_BRACKET = re.compile(r"\s*[,·\-—|]\s*|(?=[「【(（\[])")


def idle_dialogue() -> DialogueLine:
    """The empty line the HUD shows while no dialogue is on screen."""
    return DialogueLine(
        is_demo=False,
        speaker=SpeakerInfo(name_original=""),
        tokens=[],
        full_original="",
        translation_natural="",
    )


def parse_speaker(text: str, language: str = DEFAULT_LANGUAGE) -> SpeakerInfo:
    """Keep only the speaker's name from OCR's speaker text; the title is thrown away.

    In the game the title sits next to the name in smaller text; OCR reads both as one line,
    e.g. "布兰琪 「蒙德百货」售货员" -> name "布兰琪". The HUD shows the speaker and the line,
    not the title. Only Chinese names get pinyin.
    """
    chinese = get_language(language).chinese
    cleaned = text.strip().lstrip("、,， ")  # OCR sometimes picks up stray punctuation first
    splitter = TITLE_START if chinese else TITLE_BRACKET
    name = splitter.split(cleaned, maxsplit=1)[0].strip()
    if not name:
        return SpeakerInfo(name_original="")
    return SpeakerInfo(
        name_original=name,
        pronunciation=(word_pinyin(name) or None) if chinese else None,
    )


def plain_tokens(line: str, spaced: bool) -> list[AnnotatedToken]:
    """Display units for a language with no pinyin or dictionary (everything but Chinese).

    Languages that put spaces between words are split into words, each keeping the space
    after it so the line reads naturally when it wraps. Japanese and Thai have no spaces, so
    they are split into single characters, which lets a long line wrap anywhere.
    """
    if spaced:
        return [AnnotatedToken(text=word) for word in re.findall(r"\S+\s*", line)]
    return [AnnotatedToken(text=character) for character in line if not character.isspace()]


def dialogue_from_ocr(
    speaker: str,
    line: str,
    lexicon: Lexicon | None = None,
    language: str = DEFAULT_LANGUAGE,
) -> DialogueLine:
    """Segment the line into words, add pinyin, and attach whatever the dictionary knows.

    Only Chinese gets the full treatment (words, pinyin, meanings, grammar). Any other game
    language is shown as plain text, since there is no dictionary for it.

    The translation is left empty: it is for a translator to fill in later.
    """
    language = normalise(language)
    line = line.strip() or speaker.strip()
    spec = get_language(language)

    if not spec.chinese:
        return DialogueLine(
            is_demo=False,
            speaker=parse_speaker(speaker, language),
            tokens=plain_tokens(line, spec.spaced),
            full_original=line,
            translation_natural="",
            language=language,
        )

    lexicon = lexicon or get_lexicon()

    tokens: list[AnnotatedToken] = []  # every word and punctuation mark, in order
    vocabulary = []  # dictionary entries for the Vocabulary tab, each word once
    segments = []  # word / pinyin / meaning rows for the word-by-word breakdown
    glosses = []  # short English per known word, joined into a literal translation
    seen: set[str] = set()  # words that already have their vocabulary entry and breakdown row

    # One pass over the words builds all four views of the line at once: the display tokens,
    # the Vocabulary tab, the Breakdown rows and the word-for-word reading.
    for word in words(line):
        if not word.strip():
            continue
        if not has_hanzi(word):  # punctuation, numbers, Latin text: shown plain
            tokens.append(AnnotatedToken(text=word))
            continue

        entry = lexicon.lookup(word)
        pinyin = pinyin_of(word)
        tokens.append(
            AnnotatedToken(
                text=word,
                pronunciation=pinyin or None,
                category=entry.category if entry else VocabCategory.ORDINARY,
                vocab_key=word if entry else None,  # only known words are clickable
            )
        )
        # The rest is once per distinct word: a repeated word adds no second list entry or row.
        if word in seen:
            continue
        seen.add(word)
        gloss = lexicon.gloss(word) if entry else ""
        if entry:
            if len(vocabulary) < MAX_VOCAB:
                vocabulary.append(entry)
            if gloss:
                glosses.append(gloss)
        # The breakdown lists every Chinese word, known to the dictionary or not, so the
        # learner sees the whole sentence piece by piece. Short gloss for the literal reading;
        # the row itself shows the fuller dictionary senses when we have them.
        segments.append(
            SentenceSegment(
                word=word,
                pronunciation=pinyin,
                meaning=(entry.meaning if entry else "") or gloss,
                detail=entry.definition if entry else None,
                category=entry.category if entry else VocabCategory.ORDINARY,
                known=entry is not None,
            )
        )

    return DialogueLine(
        is_demo=False,
        speaker=parse_speaker(speaker, language),
        tokens=tokens,
        full_original=line,
        translation_natural="",
        translation_literal=" ".join(glosses) or None,
        vocabulary=vocabulary,
        segments=segments,
        # The grammar rules are written for simplified characters.
        grammar=find_grammar(line) if language == "zh-Hans" else [],
        language=language,
    )


def preview_dialogue() -> DialogueLine:
    """Fixed sample line for the settings preview and `--demo`; never produced by capture."""
    line = dialogue_from_ocr("派蒙", "你好，旅行者！欢迎来到蒙德！", Lexicon())
    return line.model_copy(
        update={"translation_natural": "Hello, Traveler! Welcome to Mondstadt.", "is_demo": True}
    )
