"""Live dialogue: OCR text in, an annotated line (words, pinyin, meanings) out.

The game language chosen in the settings decides how the line is annotated: Chinese gets
pinyin, meanings and grammar notes; other languages are shown as plain text."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from src.log import log
from src.models.dialogue import DialogueLine
from src.models.settings import SettingsStore
from src.services.lexicon import get_lexicon
from src.services.ocr_dialogue import dialogue_from_ocr


class LiveDialogue(QObject):
    """Owns the dictionary and builds a `DialogueLine` from each OCR result.

    There is no translator yet. To add one, fill `translation_natural` in `build`.
    """

    # The dictionary finished loading: the HUD rebuilds the current line to show meanings.
    resources_changed = pyqtSignal()

    def __init__(self, store: SettingsStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.lexicon = get_lexicon()
        self.stopped = False

    def start(self) -> None:
        self.lexicon.load_async(self.on_lexicon_loaded)

    def stop(self) -> None:
        self.stopped = True

    def on_lexicon_loaded(self) -> None:
        """Runs on the dictionary's loader thread, not the Qt main thread."""
        if self.lexicon.error:
            log("dictionary", f"not loaded, words will have no meanings: {self.lexicon.error}")
        if self.stopped:
            return
        try:
            self.resources_changed.emit()  # Qt queues this onto the main thread
        except RuntimeError:  # Qt already shut down
            self.stopped = True

    def build(self, speaker: str, line: str) -> DialogueLine:
        return dialogue_from_ocr(speaker, line, self.lexicon, self.store.current.source_language)
