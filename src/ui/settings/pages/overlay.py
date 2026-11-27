"""Settings > Overlay: how the HUD window behaves on top of the game.

Covers when the HUD is visible (only with Genshin in front, fading under the cursor), whether
mouse clicks pass through it to the game, its size and position, and a button to quit the app.

All toggles and sliders edit `AppSettings` fields (`src/models/settings.py`):
`show_only_when_focused`, `hide_on_hover`, `hover_opacity`, `click_through`, `hud_scale` and
`locked`. The two buttons do not edit settings; they call back into the overlay window, which
passes `on_reset_position` and `on_quit` through the settings window to this page.
"""

from __future__ import annotations

from collections.abc import Callable

from src.models.settings import SettingsStore
from src.ui.settings.page import SettingsPage


class OverlayPage(SettingsPage):
    """The "Overlay" category: HUD visibility, click-through, size, position and quitting.

    `on_reset_position` re-docks the HUD at its default spot; `on_quit` quits the app. Either
    may be None (e.g. when the window is built without an overlay), in which case the matching
    button does nothing.
    """

    # English title; translated by the settings window when added to the category list.
    TITLE = "Overlay"

    def __init__(
        self,
        store: SettingsStore,
        on_reset_position: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ):
        super().__init__(store, self.TITLE, "How the HUD sits on top of Genshin.")

        # ---- when the HUD is shown -----------------------------------------------------------
        self.section("Visibility")
        self.toggle(
            "show_only_when_focused",
            "Only show while Genshin is in front",
            "The HUD hides when you switch to another app and returns with the game.",
        )
        self.toggle(
            "hide_on_hover",
            "Fade when the cursor is over the HUD",
            "Lets you see and click the game underneath. Hold Alt on Windows or Option on macOS to bring it back and use it.",
        )
        # How visible the HUD stays while faded (used with "Fade when the cursor is over the
        # HUD"). Capped at 60% so a faded HUD is still clearly see-through; 0 shows
        # "Invisible" instead of "0%".
        self.slider(
            "hover_opacity",
            "Opacity while faded",
            0,
            60,
            unit="%",
            zero_text="Invisible",
            hint="0% hides the HUD completely; higher values leave a ghost of it.",
        )
        self.toggle(
            "click_through",
            "Clicks always pass through to the game",
            "Only the title bar stays clickable and draggable. Hold Alt on Windows or Option on macOS to click anywhere.",
        )

        # ---- size and placement --------------------------------------------------------------
        self.section("Position and size")
        # Percent of the default HUD size (100 = default). Only the HUD's slot is scaled; font
        # sizes are separate settings on the Appearance page.
        self.slider(
            "hud_scale",
            "HUD size",
            85,
            130,
            unit="%",
            hint="Scales the slot the HUD is docked in. Text sizes are set under Appearance.",
        )
        # Same setting as the padlock button in the HUD's title bar; the page's sync() keeps
        # the two in step.
        self.toggle(
            "locked",
            "Lock position",
            "Stops the title bar from dragging the HUD. Also on the padlock in the HUD.",
        )
        # `x and x()` calls the callback only if one was supplied, so a missing callback makes
        # the button do nothing instead of raising.
        self.button(
            "Reset HUD position",
            lambda: on_reset_position and on_reset_position(),
            "Drag the HUD by its title bar to move it. It keeps its place relative to the Genshin "
            "window; this snaps it back to the top-right corner.",
        )

        # ---- quitting ------------------------------------------------------------------------
        self.section("Session")
        self.button(
            "Turn HUD off",
            lambda: on_quit and on_quit(),
            "Quits Genshin Dialogue Translator and stops capturing.",
            danger=True,
        )
