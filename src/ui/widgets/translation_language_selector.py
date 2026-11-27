"""Compact HUD menu for choosing the language dialogue is translated into."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal

from src.i18n import t
from src.ui.widgets.popup_combo import PopupComboBox


class TranslationLanguageSelector(PopupComboBox):
    """A small English/Chinese picker alongside the game's OCR language picker."""

    language_changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent, align_right=True)
        self.setObjectName("languageMenu")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.addItem("中文", "zh-Hans")
        self.addItem("English", "en")
        self.setMaxVisibleItems(self.count())
        self.retranslate()
        self.currentIndexChanged.connect(self.on_index)
        self.currentIndexChanged.connect(lambda _: self.updateGeometry())

    def sizeHint(self) -> QSize:
        text_width = self.fontMetrics().horizontalAdvance(self.currentText())
        return QSize(text_width + 1 + 9 + 4 + 20 + 1, 26)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def on_index(self, index: int) -> None:
        self.language_changed.emit(self.itemData(index))

    def set_language(self, code: str) -> None:
        """Select English or Chinese without emitting a user-change signal."""
        code = "en" if code == "en" else "zh-Hans"
        for index in range(self.count()):
            if self.itemData(index) == code:
                if index != self.currentIndex():
                    self.setCurrentIndex(index)
                self.update_tooltip()
                break

    def retranslate(self) -> None:
        self.setAccessibleName(t("Translation language"))
        self.update_tooltip()

    def update_tooltip(self) -> None:
        self.setToolTip(
            f"{t('Translation language')}: "
            f"{t('the language dialogue is translated into')}"
        )
