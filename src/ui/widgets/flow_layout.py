"""Flow layout for wrapping pronunciation token groups.

Qt has no built-in layout that places widgets left-to-right and wraps them onto a
new line when the row is full (like words in a paragraph). This module provides
one. It is used by `AnnotatedDialogue` (the Dialogue tab of the HUD) to lay out
one `PronunciationToken` per word: hanzi with pinyin stacked above it. When the
HUD is narrow, the words wrap onto extra lines just like text would.

The layout supports "height for width": given a width, it can report how tall it
needs to be. The overlay window uses that to size the HUD to its content.
"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtWidgets import QLayout, QLayoutItem, QWidget, QWidgetItem


class FlowLayout(QLayout):
    """A QLayout that arranges items in rows, wrapping to a new row when one is full.

    Every item keeps its own `sizeHint()` size; nothing is stretched. Items in a
    row are top-aligned, and each row is as tall as its tallest item.
    """

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 8, v_spacing: int = 6):
        """Create the layout.

        `margin` is applied on all four sides. `h_spacing` is the gap between items
        in a row and `v_spacing` is the gap between rows.
        """
        super().__init__(parent)
        # QLayout is abstract about storage: subclasses must keep their own item list
        # and expose it through count() / itemAt() / takeAt().
        self.layout_items: list[QLayoutItem] = []
        self.h_spacing = h_spacing
        self.v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addWidget(self, widget: QWidget) -> None:
        """Append a widget at the end of the flow (wraps it in a QWidgetItem)."""
        self.addItem(QWidgetItem(widget))

    def addItem(self, item: QLayoutItem) -> None:
        """Append a layout item. Qt calls this for every item added to the layout."""
        self.layout_items.append(item)
        # Make sure the widget is a child of the widget this layout manages, otherwise
        # it would be a separate top-level window (or invisible) instead of being drawn
        # inside the flow.
        if widget := item.widget():
            widget.setParent(self.parentWidget())

    def invalidate(self) -> None:
        """Drop cached geometry and also repaint the owning widget.

        The base implementation only marks the layout dirty; repainting the parent
        too avoids stale pixels from the previous set of tokens lingering on screen.
        """
        super().invalidate()
        if self.parentWidget():
            self.parentWidget().update()

    def count(self) -> int:
        """Number of items in the layout (required QLayout override)."""
        return len(self.layout_items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        """Return the item at `index` without removing it, or None if out of range.

        Qt relies on this returning None past the end to know when to stop iterating.
        """
        if 0 <= index < len(self.layout_items):
            return self.layout_items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        """Remove and return the item at `index`, or None if out of range.

        The widget itself is not deleted; callers decide what to do with it.
        """
        if 0 <= index < len(self.layout_items):
            return self.layout_items.pop(index)
        return None

    def expandingDirections(self):
        """Tell Qt this layout never wants to grow beyond its hint in either direction."""
        # Qt.Orientation(0) means "no orientation": neither horizontal nor vertical.
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        """Our height depends on our width (narrower means more rows), so say so."""
        return True

    def heightForWidth(self, width: int) -> int:
        """Height needed to show every item when the layout is `width` pixels wide.

        Runs the real layout algorithm in "test only" mode, which measures without
        moving any widgets.
        """
        return self.do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        """Called by Qt when the layout is given its final rectangle: place the items."""
        super().setGeometry(rect)
        self.do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        """Preferred size. Real height comes from heightForWidth, so the minimum will do."""
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        """Smallest usable size: big enough for the largest single item, plus margins.

        In the extreme case every item sits on its own row, so the layout can never
        be narrower than its widest item.
        """
        size = QSize()
        for item in self.layout_items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def do_layout(self, rect: QRect, test_only: bool) -> int:
        """Walk the items left to right, wrapping when a row is full.

        If `test_only` is True, only measure. Otherwise also move each item into
        place. Returns the total height used inside `rect` (including margins).
        """
        x = rect.x()
        y = rect.y()
        line_height = 0
        # Shrink the rectangle by the contents margins; items are placed inside this.
        m = self.contentsMargins()
        effective = rect.adjusted(+m.left(), +m.top(), -m.right(), -m.bottom())
        x = effective.x()
        y = effective.y()
        # QRect.right() is the last pixel column inside the rect (x + width - 1).
        max_x = effective.right()

        for item in self.layout_items:
            w = item.sizeHint().width()
            h = item.sizeHint().height()
            # Where the next item would start if this one stays on the current row.
            next_x = x + w + self.h_spacing
            # `next_x - h_spacing` is this item's right edge. If it sticks out past the
            # row, start a new row. The `line_height > 0` check means the first item of
            # a row is never wrapped: an item wider than the whole row simply overflows
            # on its own line instead of producing endless empty rows.
            if next_x - self.h_spacing > max_x and line_height > 0:
                x = effective.x()
                y += line_height + self.v_spacing
                next_x = x + w + self.h_spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
            x = next_x
            # A row is as tall as its tallest item (e.g. a token with pinyin vs. bare punctuation).
            line_height = max(line_height, h)

        # Bottom of the last row, measured from the top of `rect`, plus the bottom margin
        # (the top margin is already included because `y` started at effective.y()).
        return y + line_height - rect.y() + m.bottom()
