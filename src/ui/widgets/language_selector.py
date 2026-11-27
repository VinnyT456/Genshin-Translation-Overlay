"""Drop-down for picking the game's text language, shown in the HUD's speaker row.

Genshin can be played in fourteen text languages, and the OCR needs to know which one to read
(see `src/capture/languages.py`: each language maps to one of four recognition models). This
button sits in the HUD's speaker row; picking a language writes `source_language` into
the settings, and capture switches models straight away.

It is a `PopupComboBox` that is only as wide as the language currently shown, with the menu
opening right-aligned below it.
"""

from PyQt6.QtCore import QSize, Qt, pyqtSignal

from src.capture.languages import LANGUAGES, normalise
from src.i18n import t
from src.ui.widgets.popup_combo import PopupComboBox


class LanguageSelector(PopupComboBox):
    """A compact combo box listing every game language, each written in its own language.

    Each item's user data is the language code, so it can be read back whatever the
    display text is.
    """

    # Emitted with the newly chosen language code, e.g. "ja".
    language_changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent, align_right=True)
        self.setObjectName("languageMenu")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        for language in LANGUAGES:
            self.addItem(language.name, language.code)
        self.setMaxVisibleItems(len(LANGUAGES))  # no scrolling in a list this short
        self.retranslate()
        self.currentIndexChanged.connect(self.on_index)
        self.currentIndexChanged.connect(lambda _: self.updateGeometry())

    def sizeHint(self) -> QSize:
        """Only as wide as the current label, with compact HUD menu padding."""
        text_width = self.fontMetrics().horizontalAdvance(self.currentText())
        return QSize(text_width + 1 + 9 + 4 + 20 + 1, 26)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def on_index(self, index: int) -> None:
        """The user picked a language: report it."""
        self.language_changed.emit(self.itemData(index))

    def set_language(self, code: str) -> None:
        """Show `code` as the chosen language without announcing a change."""
        code = normalise(code)
        for index in range(self.count()):
            if self.itemData(index) == code:
                if index != self.currentIndex():
                    self.setCurrentIndex(index)
                break

    def retranslate(self) -> None:
        """Re-apply the translated tooltip after the interface language changes.

        The language names themselves stay in their own language on purpose, so someone
        can always find theirs.
        """
        self.setToolTip(t("Game language: the language of the dialogue on screen"))
        self.setAccessibleName(t("Game language"))
        self.updateGeometry()
