"""Data shapes for one line of NPC dialogue and everything the HUD shows about it.

Pipeline: screen capture + OCR produce the speaker and line text; `dialogue_from_ocr` in
src/services/ocr_dialogue.py splits the line into words, adds pinyin and dictionary entries,
and returns a `DialogueLine`. `OverlayWindow` (src/ui/overlay/window.py) then hands that
object to each HUD widget:

    DialogueLine.speaker      -> SpeakerCard
    DialogueLine.tokens       -> AnnotatedDialogue (one PronunciationToken per word)
    DialogueLine.translation_* -> TranslationPanel
    DialogueLine.vocabulary   -> Vocabulary tab and the dictionary popup
    DialogueLine.segments     -> Breakdown tab (word by word)
    DialogueLine.grammar      -> Breakdown tab (grammar notes)

These are pydantic models: fields are validated on creation, and `model_copy(update=...)` is
used to derive variants (e.g. the demo line).
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class LearningMode(str, Enum):
    """How much help the HUD gives. Chosen from the menu in the HUD's speaker row.

    Subclassing `str` means each member is also its plain string value ("guided"...), which
    is how it is stored in the user's preferences (see `AppSettings.save` in
    src/models/settings.py) and compared against raw strings.

    GUIDED     pinyin and translation shown
    IMMERSION  translation hidden until revealed
    CHALLENGE  no pinyin, translation hidden
    COMPACT    everything shown, smaller text
    """

    GUIDED = "guided"
    IMMERSION = "immersion"
    CHALLENGE = "challenge"
    COMPACT = "compact"


class VocabCategory(str, Enum):
    """What kind of word a token is. Decides its colour (`CATEGORY_COLORS` in
    src/theme/colors.py, keyed by these string values) and the label in the dictionary popup.
    """

    ORDINARY = "ordinary"  # regular Chinese vocabulary
    CHARACTER = "character"  # names of Genshin characters
    LOCATION = "location"
    ITEM = "item"
    WEAPON = "weapon"
    ELEMENT = "element"  # Anemo, Geo, ...
    GAME_TERM = "game_term"  # other Genshin-specific terms; drawn in the accent colour


class SpeakerInfo(BaseModel):
    """The NPC who is speaking. Only `name_original` is required; empty means "nobody"."""

    name_original: str  # name in Chinese, as read from the screen
    name_localized: str | None = None  # e.g. English name
    pronunciation: str | None = None  # pinyin of the name
    pronunciation_localized: str | None = None  # pinyin when the translated name is Chinese


class VocabularyEntry(BaseModel):
    """A dictionary entry for one word, as shown in the Vocabulary tab and dictionary popup."""

    surface: str  # the word exactly as written (hanzi)
    pronunciation: str | None = None  # pinyin
    meaning: str  # short gloss, one line
    part_of_speech: str | None = None
    category: VocabCategory = VocabCategory.ORDINARY
    definition: str | None = None  # longer explanation, wraps in the popup
    example_sentence: str | None = None


class SentenceSegment(BaseModel):
    """One row of a word-by-word breakdown of the line: word, its pinyin and a short meaning."""

    word: str
    pronunciation: str | None = None
    meaning: str  # "" when the dictionary does not know the word
    detail: str | None = None  # extra senses beyond `meaning`, when the dictionary has them
    category: VocabCategory = VocabCategory.ORDINARY
    known: bool = False  # True when the dictionary has an entry, so the row can open it


class GrammarPattern(BaseModel):
    """A grammar note for the Breakdown tab, e.g. pattern "因为…所以…" meaning "because … so …"."""

    pattern: str
    meaning: str
    explanation: str | None = None
    examples: list[str] = Field(default_factory=list)


class AnnotatedToken(BaseModel):
    """One display unit: surface form with optional pinyin and category."""

    text: str  # a word, or a single punctuation mark / non-Chinese chunk
    pronunciation: str | None = None  # pinyin; None for punctuation and non-Chinese text
    category: VocabCategory = VocabCategory.ORDINARY
    vocab_key: str | None = None  # lookup key in dictionary service


class DialogueLine(BaseModel):
    """Presentation model for a single dialogue line (demo or live)."""

    speaker: SpeakerInfo
    tokens: list[AnnotatedToken]  # the line split into words, in reading order
    full_original: str  # the whole line as plain text; empty means nothing on screen
    translation_natural: str  # fluent selected-language translation; empty until one is available
    translation_literal: str | None = None  # dictionary glosses joined word by word
    vocabulary: list[VocabularyEntry] = Field(default_factory=list)  # known words, each once
    segments: list[SentenceSegment] = Field(default_factory=list)  # every word, in order
    grammar: list[GrammarPattern] = Field(default_factory=list)  # patterns found in the line
    is_demo: bool = True  # True for the fixed sample line, False for lines read from the game
    # The game text language the line was read in (a code from src/capture/languages.py). Only
    # Chinese lines get pinyin, dictionary meanings and grammar notes.
    language: str = "zh-Hans"
    # True when a Chinese line should be shown as plain continuous text rather than segmented
    # ruby/underline tokens.
    plain_display: bool = False
