"""The HUD's top bar: brand mark, tab switcher, and window controls.

This is the first row of the overlay panel (`OverlayWindow.build_layout` in
`src/ui/overlay/window.py`), sitting above a thin rule and the speaker row. From
left to right it holds:

    [star mark] [app name] [Dialogue|Vocabulary|Breakdown] ..stretch.. [journal] [settings] [lock]

The overlay window also uses the header as a drag handle for moving the HUD.
The header itself holds no state beyond what it displays; it reports user
actions through signals and the window updates the settings store.
"""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from src.branding import APP_NAME
from src.i18n import t
from src.models.settings import AppSettings
from src.theme import colors
from src.ui.widgets.icon_button import IconButton
from src.ui.widgets.icons import star_mark
from src.ui.widgets.segmented_tabs import SegmentedTabs

TAB_LABELS = ["Dialogue", "Vocabulary", "Breakdown"]  # English keys; shown through t()


class OverlayHeader(QWidget):
    """Brand, tab switcher, status, and window controls in one row."""

    # Gear button pressed: the window opens the Settings window.
    settings_clicked = pyqtSignal()
    # Book button pressed: the window opens the vocabulary journal.
    journal_clicked = pyqtSignal()
    # Lock button toggled by the user: True = HUD position locked (not draggable).
    lock_toggled = pyqtSignal(bool)
    # A tab was picked: 0 = Dialogue, 1 = Vocabulary, 2 = Grammar (order of TAB_LABELS).
    tab_changed = pyqtSignal(int)

    def __init__(self, parent=None):
        """Create the header's child widgets, wire their signals, and lay them out."""
        super().__init__(parent)
        # Fixed height keeps the header from growing when the HUD is resized taller;
        # 30px fits the 28px icon buttons with a pixel of slack on each side.
        self.setFixedHeight(30)

        # Gold star logo. `show_brand` mirrors the user setting; the label's actual
        # visibility also depends on the header width (see resizeEvent).
        self.mark = QLabel()
        self.show_brand = True
        self.mark.setPixmap(star_mark(colors.ACCENT_GOLD, 18))
        self.mark.setFixedSize(18, 18)

        self.title_label = QLabel(APP_NAME)
        self.title_label.setObjectName("hudBrand")  # styled in hud_style.py

        # Tab switcher; its index change is forwarded unchanged as tab_changed.
        self.tab_bar = SegmentedTabs([t(x) for x in TAB_LABELS])
        self.tab_bar.changed.connect(self.tab_changed.emit)

        # The lock button shows an open padlock normally and a closed one when checked.
        self.journal_btn = IconButton("book-open", t("Journal"))
        self.settings_btn = IconButton("settings", t("Settings"))
        self.lock_btn = IconButton("lock-open", t("Lock position"), checked_icon="lock")
        self.lock_btn.setCheckable(True)

        self.journal_btn.clicked.connect(self.journal_clicked.emit)
        self.settings_btn.clicked.connect(self.settings_clicked.emit)
        self.lock_btn.toggled.connect(self.on_lock)

        # One horizontal row: identity and tabs on the left, icon buttons on the right.
        # The stretch after the tabs pushes the buttons to the edge; every widget is
        # vertically centred in the 30px row.
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        center = Qt.AlignmentFlag.AlignVCenter
        row.addWidget(self.mark, 0, center)
        row.addSpacing(8)
        row.addWidget(self.title_label, 0, center)
        row.addSpacing(16)
        row.addWidget(self.tab_bar, 0, center)
        row.addStretch(1)  # pushes the icon buttons to the right edge
        row.addSpacing(12)
        row.addWidget(self.journal_btn, 0, center)
        row.addSpacing(2)
        row.addWidget(self.settings_btn, 0, center)
        row.addSpacing(2)
        row.addWidget(self.lock_btn, 0, center)

    def apply_settings(self, settings: AppSettings) -> None:
        """Sync the header with the current settings (theme, language, lock state)."""
        # Re-render the star in case the accent colour changed with the theme.
        self.mark.setPixmap(star_mark(colors.ACCENT_GOLD, 18))
        self.show_brand = settings.show_brand
        self.title_label.setVisible(self.show_brand and self.brand_fits(self.width()))
        # Update the lock button silently: without blockSignals, setChecked would emit
        # toggled -> lock_toggled -> settings update -> apply_settings again (a loop).
        with QSignalBlocker(self.lock_btn):
            self.lock_btn.setChecked(settings.locked)
        # The button normally refreshes its icon on toggled, but that signal was
        # blocked above, so refresh by hand.
        self.lock_btn.refresh_icon()
        # Re-apply every translated string so a language change takes effect immediately.
        self.lock_btn.setToolTip(t("Unlock position" if settings.locked else "Lock position"))
        self.tab_bar.set_labels([t(x) for x in TAB_LABELS])
        self.settings_btn.setToolTip(t("Settings"))
        self.settings_btn.setAccessibleName(t("Settings"))
        self.journal_btn.setToolTip(t("Journal"))
        self.journal_btn.setAccessibleName(t("Journal"))

    def brand_fits(self, width: int) -> bool:
        """Is there room for the app name next to the tabs and buttons in a header `width` wide?

        Measured from the real widgets, so it stays right for other languages and fonts. If
        the name did not fit, Qt would squeeze the tab labels instead and cut them off.
        """
        needed = (
            self.mark.width()
            + 8  # gap after the star
            + self.title_label.sizeHint().width()
            + 16  # minimum breathing room between the name and the tabs
            + self.tab_bar.sizeHint().width()
            + 12  # gap before the buttons
            + self.journal_btn.sizeHint().width()
            + 2
            + self.settings_btn.sizeHint().width()
            + 2
            + self.lock_btn.sizeHint().width()
        )
        return width >= needed

    def resizeEvent(self, event) -> None:
        """Hide the app name when the header gets too narrow to show it beside the tabs."""
        self.title_label.setVisible(self.show_brand and self.brand_fits(event.size().width()))
        super().resizeEvent(event)

    def on_lock(self, locked: bool) -> None:
        """The user clicked the lock button: update its tooltip and report the new state."""
        self.lock_btn.setToolTip(t("Unlock position" if locked else "Lock position"))
        self.lock_toggled.emit(locked)
