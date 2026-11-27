"""Settings > About: what the app is, plus the "Reset all settings" escape hatch.

The page has no bound settings of its own; its only control is a destructive button that, after
a confirmation dialog, calls `SettingsStore.reset()`. That restores every `AppSettings` field to
its default, and because every page and the HUD subscribe to the store, the whole app updates at
once.
"""

from __future__ import annotations


from PyQt6.QtWidgets import QMessageBox

from src.i18n import t
from src.models.settings import SettingsStore
from src.ui.settings.page import SettingsPage


class AboutPage(SettingsPage):
    """The "About" category: app description and a reset-to-defaults button."""

    # English title; translated by the settings window when added to the category list.
    TITLE = "About"

    def __init__(self, store: SettingsStore):
        super().__init__(store, self.TITLE, "Genshin Dialogue Translator, a Chinese-learning HUD for Genshin Impact.")
        self.section("Data")
        # The button only opens the confirmation; the actual reset happens in confirm_reset.
        self.button(
            "Reset all settings",
            self.confirm_reset,
            "Restores every preference on every page to its default.",
            danger=True,
        )

    def confirm_reset(self) -> None:
        """Ask for confirmation, then restore every setting to its default.

        Resetting cannot be undone, so it needs an explicit "Reset" click; closing the dialog
        or pressing Return does nothing.
        """
        # A QMessageBox built by hand (rather than QMessageBox.question) so the buttons get
        # translated labels and a destructive role.
        box = QMessageBox(self)
        box.setWindowTitle(t("Reset all settings"))
        box.setText(t("Restore every setting to its default?"))
        reset = box.addButton(t("Reset"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(t("Cancel"), QMessageBox.ButtonRole.RejectRole)
        # Return/Enter triggers Cancel, so the reset is never triggered by accident.
        box.setDefaultButton(cancel)
        # exec() blocks until the dialog closes; then check which button closed it.
        box.exec()
        if box.clickedButton() is reset:
            self.store.reset()
