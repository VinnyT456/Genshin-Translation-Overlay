"""Small square icon-only button used for the HUD's window controls.

The header (`header.py`) uses two of these at the right end of the top bar: the
gear that opens Settings and the padlock that locks the HUD's position. The icon
is a Lucide line icon from `icons.py`, re-rendered in a different colour for
each state (normal, hovered, checked). The rounded background highlight comes
from the `#hudIconBtn` rules in `src/theme/hud_style.py`.
"""

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import QPushButton

from src.theme import colors
from src.ui.widgets.icons import line_icon


class IconButton(QPushButton):
    """Square toolbar button drawn with a line icon; recolours on hover and when checked."""

    def __init__(self, icon: str, tooltip: str, parent=None, *, checked_icon: str | None = None):
        """Create the button.

        `icon` is a key of `icons.LUCIDE_PATHS`. `checked_icon`, if given, is shown
        instead while the button is checked (e.g. "lock-open" -> "lock"). The tooltip
        is also used as the accessible name, since the button has no text.
        """
        super().__init__(parent)
        self.setObjectName("hudIconBtn")
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # 28x28 is a comfortable click target; the 16px glyph leaves 6px of
        # hover-highlight padding on each side.
        self.setFixedSize(28, 28)
        self.setIconSize(QSize(16, 16))
        self.icon_name = icon
        self.checked_icon = checked_icon or icon
        # Tracked by hand because the icon colour (not just the stylesheet
        # background) changes on hover, and QIcon has no hover colour of its own.
        self.hovered = False
        # Swap glyph/colour whenever the checked state changes.
        self.toggled.connect(lambda _: self.refresh_icon())
        self.refresh_icon()

    def refresh_icon(self) -> None:
        """Re-render the icon for the current state.

        Checked wins over hovered: checked = gold accent, hovered = primary text
        colour, otherwise the dimmer secondary text colour.
        """
        name = self.checked_icon if self.isChecked() else self.icon_name
        if self.isChecked():
            color = colors.ACCENT_GOLD
        elif self.hovered:
            color = colors.TEXT_PRIMARY
        else:
            color = colors.TEXT_SECONDARY
        self.setIcon(line_icon(name, color))

    def enterEvent(self, event) -> None:
        """Mouse entered: brighten the icon."""
        self.hovered = True
        self.refresh_icon()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        """Mouse left: return the icon to its resting colour."""
        self.hovered = False
        self.refresh_icon()
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:
        """Always 28x28, matching the fixed size, so layouts never reserve extra room."""
        return QSize(28, 28)
