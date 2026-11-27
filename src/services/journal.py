"""The learner's journal: words met while playing, dialogue history, and review cards.

Every settled line is kept in dialogue history with its source and translated language codes.
Lines can be saved as sentence cards, while dictionary words met in Chinese are tracked by
`record_line`. Words the player saves (the "Save vocabulary" button) become vocabulary cards.
Cards are built from the real dialogue, as a fill-in-the-blank:

    欢迎来到＿＿城，旅行者！        <- the word 蒙德 is hidden; you remember it, then check

Review follows a simple box system (Leitner): a word you remember moves up a box and comes back
after a longer wait; one you forget goes back to box 0 and comes back right away.

Everything is kept in one small JSON file in the app's data folder; old word-only files still load.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QObject, pyqtSignal

from src.log import log
from src.models.dialogue import DialogueLine, VocabularyEntry
from src.paths import DATA_DIR

JOURNAL_PATH = DATA_DIR / "journal.json"

# Days to wait before a card comes back, by box. Box 0 means "show again today".
BOX_DAYS = (0, 1, 3, 7, 14, 30)
# A card remembers up to this many sentences it was met in, newest first.
MAX_EXAMPLES = 3
# Very long sentences make poor cards.
MAX_EXAMPLE_LENGTH = 60
# Keep a long-running play history compact while preserving every sentence the player saved.
MAX_UNSAVED_DIALOGUES = 5000


@dataclass
class JournalWord:
    """Everything remembered about one word."""

    surface: str
    pinyin: str = ""
    meaning: str = ""
    category: str = "ordinary"
    saved: bool = False  # True once the player saved it: only saved words become flashcards
    encounters: int = 0  # how many different lines it appeared in
    first_seen: str = ""  # ISO dates
    last_seen: str = ""
    examples: list[str] = field(default_factory=list)  # sentences it appeared in, newest first
    box: int = 0  # review box, see BOX_DAYS
    due: str = ""  # the day the card is next due (ISO date); empty until saved
    reviews: int = 0


@dataclass
class DialogueRecord:
    """A saved encounter with dialogue, including the language pair used to translate it."""

    id: str
    speaker: str
    original: str
    translation: str = ""
    source_language: str = ""
    target_language: str = ""
    seen_at: str = ""
    saved: bool = False
    box: int = 0
    due: str = ""
    reviews: int = 0


@dataclass(frozen=True)
class Card:
    """One flashcard, ready to show."""

    word: JournalWord
    sentence: str  # the line the word was met in; empty when none was recorded
    front: str  # the sentence with the word blanked out (or the meaning when no sentence)

    @property
    def has_sentence(self) -> bool:
        return bool(self.sentence)


def blank_out(sentence: str, word: str) -> str:
    """`sentence` with `word` replaced by a gap of the same length."""
    return sentence.replace(word, "＿" * len(word), 1)


class Journal(QObject):
    """The saved words and the review schedule. Changes are written to disk straight away."""

    changed = pyqtSignal()  # something was added, saved, removed or reviewed

    def __init__(self, path: Path = JOURNAL_PATH, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self.entries: dict[str, JournalWord] = {}
        self.dialogue_history: list[DialogueRecord] = []
        self.last_line = ""  # the line recorded last, so showing it again is not counted twice
        self.load()

    # ----- storage -----

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            log("journal", f"could not read {self.path}: {error}")
            return
        known = set(JournalWord.__dataclass_fields__)
        for item in raw.get("words", []):
            try:
                word = JournalWord(**{key: value for key, value in item.items() if key in known})
            except TypeError:
                continue  # a damaged entry should not lose the rest of the journal
            self.entries[word.surface] = word
        known_dialogue = set(DialogueRecord.__dataclass_fields__)
        for item in raw.get("dialogues", []):
            try:
                record = DialogueRecord(
                    **{key: value for key, value in item.items() if key in known_dialogue}
                )
            except (AttributeError, TypeError):
                continue  # a damaged history item should not lose the vocabulary journal
            if record.id and record.original:
                self.dialogue_history.append(record)

    def write(self) -> None:
        """Save to disk. Written to a temporary file first so a crash cannot corrupt the journal."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            partial = self.path.with_suffix(".part")
            data = {
                "words": [asdict(word) for word in self.entries.values()],
                "dialogues": [asdict(record) for record in self.dialogue_history],
            }
            partial.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(partial, self.path)
        except OSError as error:
            log("journal", f"could not save the journal: {error}")

    def commit(self) -> None:
        self.write()
        self.changed.emit()

    def record_dialogue(
        self,
        speaker: str,
        original: str,
        *,
        translation: str | None = None,
        source_language: str = "",
        target_language: str = "",
        record_id: str | None = None,
    ) -> str:
        """Add a settled dialogue line, or fill in its translation when it arrives later."""
        if not original.strip():
            return record_id or ""
        record = next(
            (item for item in self.dialogue_history if record_id and item.id == record_id),
            None,
        )
        if record is None:
            record = DialogueRecord(
                id=record_id or uuid4().hex,
                speaker=speaker.strip(),
                original=original.strip(),
                source_language=source_language,
                target_language=target_language,
                seen_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            self.dialogue_history.append(record)
            unsaved = [item for item in self.dialogue_history if not item.saved]
            if len(unsaved) > MAX_UNSAVED_DIALOGUES:
                keep_ids = {item.id for item in unsaved[-MAX_UNSAVED_DIALOGUES:]}
                self.dialogue_history = [
                    item for item in self.dialogue_history if item.saved or item.id in keep_ids
                ]
        else:
            record.speaker = speaker.strip()
            record.original = original.strip()
            record.source_language = source_language or record.source_language
            record.target_language = target_language or record.target_language
        if translation is not None:
            record.translation = translation.strip()
        self.commit()
        return record.id

    def dialogues(self, search: str = "", saved_only: bool = False) -> list[DialogueRecord]:
        """History, newest first; search checks speaker, source, and translated text."""
        needle = search.strip().casefold()
        found = [
            item for item in self.dialogue_history
            if (not saved_only or item.saved)
            and (
                not needle
                or needle in f"{item.speaker} {item.original} {item.translation}".casefold()
            )
        ]
        return sorted(found, key=lambda item: item.seen_at, reverse=True)

    def set_dialogue_saved(self, record_id: str, saved: bool, today: date | None = None) -> None:
        """Save or remove a whole dialogue line as a sentence flashcard."""
        record = next((item for item in self.dialogue_history if item.id == record_id), None)
        if record is None or record.saved == saved:
            return
        record.saved = saved
        if saved:
            record.box = 0
            record.due = (today or date.today()).isoformat()
        else:
            record.due = ""
        self.commit()

    def due_dialogues(self, today: date | None = None) -> list[DialogueRecord]:
        """Saved sentence cards whose review date has arrived, oldest first."""
        stamp = (today or date.today()).isoformat()
        due = [item for item in self.dialogue_history if item.saved and item.due <= stamp]
        return sorted(due, key=lambda item: (item.due, item.seen_at))

    def grade_dialogue(self, record_id: str, remembered: bool, today: date | None = None) -> None:
        """Move a sentence card through the same spaced schedule as vocabulary cards."""
        record = next((item for item in self.dialogue_history if item.id == record_id), None)
        if record is None:
            return
        record.reviews += 1
        record.box = min(record.box + 1, len(BOX_DAYS) - 1) if remembered else 0
        record.due = ((today or date.today()) + timedelta(days=BOX_DAYS[record.box])).isoformat()
        self.commit()

    # ----- recording what was met -----

    def record_line(self, line: DialogueLine, today: date | None = None) -> None:
        """Note every dictionary word of a line that was just read from the game."""
        if line.is_demo or not line.full_original or line.full_original == self.last_line:
            return
        self.last_line = line.full_original
        stamp = (today or date.today()).isoformat()
        for entry in line.vocabulary:
            word = self.entry_for(entry)
            word.encounters += 1
            word.first_seen = word.first_seen or stamp
            word.last_seen = stamp
            self.remember_example(word, line.full_original)
        self.commit()

    def entry_for(self, entry: VocabularyEntry) -> JournalWord:
        """The journal's record of a word, created the first time it is seen."""
        word = self.entries.get(entry.surface)
        if word is None:
            word = JournalWord(entry.surface)
            self.entries[entry.surface] = word
        # Keep the dictionary details current (the dictionary may have improved).
        word.pinyin = entry.pronunciation or word.pinyin
        word.meaning = entry.meaning or word.meaning
        word.category = entry.category.value
        return word

    @staticmethod
    def remember_example(word: JournalWord, sentence: str) -> None:
        if len(sentence) > MAX_EXAMPLE_LENGTH or sentence in word.examples:
            return
        word.examples.insert(0, sentence)
        del word.examples[MAX_EXAMPLES:]

    # ----- saving words -----

    def is_saved(self, surface: str) -> bool:
        word = self.entries.get(surface)
        return bool(word and word.saved)

    def save_word(self, entry: VocabularyEntry, sentence: str = "", today: date | None = None) -> None:
        """Save a word: it becomes a flashcard, due today."""
        word = self.entry_for(entry)
        if not word.saved:
            word.saved = True
            word.box = 0
            word.due = (today or date.today()).isoformat()
        if sentence:
            self.remember_example(word, sentence)
        word.first_seen = word.first_seen or (today or date.today()).isoformat()
        self.commit()

    def set_saved(self, surface: str, saved: bool, today: date | None = None) -> None:
        """Save or unsave a word the journal already knows (the star button in the journal)."""
        word = self.entries.get(surface)
        if word is None:
            return
        if saved and not word.saved:
            word.saved = True
            word.box = 0
            word.due = (today or date.today()).isoformat()
            self.commit()
        elif not saved:
            self.unsave_word(surface)

    def unsave_word(self, surface: str) -> None:
        """Take a word off the flashcards. It stays in the journal as a word seen."""
        word = self.entries.get(surface)
        if word and word.saved:
            word.saved = False
            word.due = ""
            self.commit()

    # ----- looking things up -----

    def words(self, saved_only: bool = False, search: str = "") -> list[JournalWord]:
        """Journal words, most recently seen first. `search` matches hanzi, pinyin or meaning."""
        needle = search.strip().lower()
        found = [
            word
            for word in self.entries.values()
            if (word.saved or not saved_only)
            and (not needle or needle in f"{word.surface} {word.pinyin} {word.meaning}".lower())
        ]
        return sorted(found, key=lambda word: (word.last_seen, word.encounters), reverse=True)

    def counts(self, today: date | None = None) -> tuple[int, int, int]:
        """(words saved, words seen, cards due today)."""
        saved = sum(1 for word in self.entries.values() if word.saved)
        return saved, len(self.entries), len(self.due_cards(today))

    # ----- flashcards -----

    def make_card(self, word: JournalWord) -> Card:
        """Build a card for `word` from one of the sentences it was met in."""
        usable = [sentence for sentence in word.examples if word.surface in sentence]
        if not usable:
            return Card(word=word, sentence="", front=word.meaning)
        sentence = usable[word.reviews % len(usable)]  # a different sentence each time
        return Card(word=word, sentence=sentence, front=blank_out(sentence, word.surface))

    def due_cards(self, today: date | None = None) -> list[Card]:
        """Cards to review now: saved words whose due date has come, oldest first."""
        stamp = (today or date.today()).isoformat()
        due = [word for word in self.entries.values() if word.saved and word.due <= stamp]
        due.sort(key=lambda word: (word.due, word.box))
        return [self.make_card(word) for word in due]

    def grade(self, surface: str, remembered: bool, today: date | None = None) -> None:
        """Record a review: remembered words wait longer next time, forgotten ones restart."""
        word = self.entries.get(surface)
        if word is None:
            return
        word.reviews += 1
        word.box = min(word.box + 1, len(BOX_DAYS) - 1) if remembered else 0
        word.due = ((today or date.today()) + timedelta(days=BOX_DAYS[word.box])).isoformat()
        self.commit()
