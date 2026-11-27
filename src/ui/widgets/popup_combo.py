"""QComboBox whose drop-down is a rounded, shadowed card that never clips its items.

Used by the language menus in the HUD and every drop-down in the settings window
(`choice()` in src/ui/settings/page.py). HUD menus can align their popup to the right edge.

Qt's Fusion style draws a combo's list as a square box exactly as wide as the combo itself,
which cuts off longer translated labels and clashes with the rounded HUD. This subclass
restyles the list into a card and resizes / moves it after Qt has shown it.
"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtWidgets import QComboBox, QListView, QStyledItemDelegate

from src.theme import colors

# Horizontal padding inside each row, in points. Also used by `popup_width()` so the
# measured width and the painted padding always agree.
ITEM_PAD_X = 14
EDGE = 6  # card padding around the rows
POPUP_GAP = 4  # vertical space between the bottom of the combo and the top of the card


class PopupComboBox(QComboBox):
    """Fusion draws the popup as a square, combo-wide box; this one fits its widest item.

    `align_right` anchors the card's right edge to the combo, for controls at a window edge.
    """

    def __init__(self, parent=None, *, align_right: bool = False):
        """Swap in a styleable list view and strip the popup window's default frame."""
        super().__init__(parent)
        self.align_right = align_right

        # Replace the default view with a plain QListView. A QStyledItemDelegate is needed for
        # the `QListView::item` stylesheet rules below (padding, radius, hover) to apply; the
        # default combo delegate ignores them.
        view = QListView()
        view.setItemDelegate(QStyledItemDelegate(view))
        view.setFrameShape(QListView.Shape.NoFrame)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setMouseTracking(True)  # so `:hover` follows the cursor without a button held
        self.setView(view)
        self.setMaxVisibleItems(12)

        # `view.window()` is the private top-level frame Qt wraps the list in. Making it
        # frameless and see-through means only the list's own rounded, bordered background
        # (from `restyle`) is visible, so the card's corners are truly round. The window
        # shadow comes from macOS itself.
        card = view.window()
        card.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        card.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        card.setStyleSheet("background: transparent; border: none;")
        # Qt pads the container with its own layout margins; remove them so the card fills it.
        if card.layout() is not None:
            card.layout().setContentsMargins(0, 0, 0, 0)

    def restyle(self) -> None:
        """Apply the card stylesheet using the current theme colours.

        Called every time the popup opens (not once in `__init__`) because the accent colour
        can change in Settings while the app runs, and `colors.*` is re-pointed when it does.
        """
        self.view().setStyleSheet(
            f"""
            QListView {{
                background: {colors.BG_ELEVATED};
                border: 1px solid {colors.HAIRLINE_GOLD};
                border-radius: 10px;
                padding: {EDGE}px;
                color: {colors.TEXT_PRIMARY};
                outline: none;
                font-size: 13px;
            }}
            QListView::item {{
                padding: 6px {ITEM_PAD_X}px;
                border-radius: 6px;
                min-height: 20px;
                color: {colors.TEXT_PRIMARY};
            }}
            QListView::item:hover {{ background: {colors.FILL_HOVER}; }}
            QListView::item:selected {{
                background: {colors.FILL_SELECTED};
                color: {colors.ACCENT_GOLD};
            }}
            """
        )

    def popup_width(self) -> int:
        """Width the card needs so no item text is cut off; never narrower than the combo."""
        fm = self.view().fontMetrics()
        widest = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0)
        # Text + row padding on both sides + card padding on both sides + a few points of
        # slack for the 1px border and font-metric rounding.
        return max(self.width(), widest + 2 * ITEM_PAD_X + 2 * EDGE + 8)

    def showPopup(self) -> None:
        """Open the list: restyle it, let Qt show it, then move it to where we want it."""
        self.restyle()
        super().showPopup()
        self.place_card()
        QTimer.singleShot(0, self.place_card)  # Qt may re-place the popup once it is shown

    def place_card(self) -> None:
        """Size the card to `popup_width()` and put it just below the combo.

        Left-aligned with the combo by default; with `align_right` the card's right edge lines
        up with the combo's, so a wide card grows leftwards instead of off the window.
        """
        card = self.view().window()
        if not card.isVisible():
            return  # the deferred call can arrive after the popup was already closed
        width = self.popup_width()
        below = self.mapToGlobal(QPoint(0, self.height() + POPUP_GAP))
        x = below.x() + self.width() - width if self.align_right else below.x()
        # Keep Qt's chosen height (based on item count / maxVisibleItems); only width and
        # position change.
        card.setGeometry(x, below.y(), width, card.height())
