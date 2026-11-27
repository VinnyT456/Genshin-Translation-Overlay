"""A pill-shaped segmented control: a row of mutually exclusive text buttons.

Used by `OverlayHeader` (src/ui/widgets/header.py) for the Dialogue / Vocabulary / Grammar
tabs in the HUD's header bar. The header forwards `changed` to `OverlayWindow.on_tab`, which
switches the page stack (see src/ui/overlay/window.py).

All visuals come from the HUD stylesheet (`QFrame#segmented` and `QPushButton#segment` in
src/theme/hud_style.py); this class only builds the structure.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton


class SegmentedTabs(QFrame):
    """Pill segmented control; emits the selected index."""

    # The index of the segment the user clicked (0 = first label).
    changed = pyqtSignal(int)

    def __init__(self, labels: list[str], parent=None):
        """Create one checkable segment per label; the first one starts selected."""
        super().__init__(parent)
        self.setObjectName("segmented")
        # Sizing: 28px tall frame = 2px inner margin + 24px buttons + 2px inner margin.
        # The 2px margin is the visible "track" around the selected pill.
        self.setFixedHeight(28)
        # An exclusive button group gives radio-button behaviour: checking one segment
        # unchecks the others, and the group numbers buttons by their index.
        self.button_group = QButtonGroup(self)
        self.button_group.setExclusive(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)
        for i, label in enumerate(labels):
            btn = QPushButton(label)
            btn.setObjectName("segment")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(24)
            self.button_group.addButton(btn, i)  # id == position, so ids map to tab indices
            row.addWidget(btn)
        self.button_group.button(0).setChecked(True)
        # `idClicked` fires only for real user clicks, not for `setChecked` calls, so
        # `set_index` below can move the selection without emitting `changed`.
        self.button_group.idClicked.connect(self.changed.emit)

    def set_labels(self, labels: list[str]) -> None:
        """Rename the segments in place (used when the interface language changes)."""
        for i, label in enumerate(labels):
            btn = self.button_group.button(i)
            if btn:
                btn.setText(label)

    def set_index(self, index: int) -> None:
        """Select a segment from code. Does not emit `changed` (see the note in `__init__`)."""
        btn = self.button_group.button(index)
        if btn:
            btn.setChecked(True)

    def index(self) -> int:
        """Index of the selected segment."""
        return self.button_group.checkedId()
