"""Data models shared across the app, re-exported for convenience.

    from src.models import DialogueLine, AppSettings

dialogue.py   what the HUD displays about one line of NPC dialogue
settings.py   user preferences (`AppSettings`) and the store that saves / broadcasts them
"""

from src.models.dialogue import (
    DialogueLine,
    GrammarPattern,
    LearningMode,
    SentenceSegment,
    SpeakerInfo,
    VocabCategory,
    VocabularyEntry,
)
from src.models.settings import AppSettings, SettingsStore

# Names available via `from src.models import ...`. (AnnotatedToken is not re-exported;
# import it from src.models.dialogue directly.)
__all__ = [
    "AppSettings",
    "DialogueLine",
    "GrammarPattern",
    "LearningMode",
    "SentenceSegment",
    "SettingsStore",
    "SpeakerInfo",
    "VocabCategory",
    "VocabularyEntry",
]
