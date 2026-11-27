"""Base class and form controls shared by the settings pages.

Every category in the settings window (Overlay, Appearance, Learning, ...) is a subclass of
`SettingsPage`. A subclass only *declares* its contents, for example::

    self.section("Look")
    self.slider("corner_radius", "Corner radius", 6, 24, unit=" px")

and this module does the rest:

* builds the Qt widgets and lays them out as titled "cards" inside a scrollable page;
* translates every visible string with `t()` from `src/i18n` (pages pass plain English);
* binds each control to one field of `AppSettings` (`src/models/settings.py`) by name: changing
  the control calls `store.update(<field>=<value>)`, and `sync()` pushes store values back into
  the controls when the settings change elsewhere.

Visual styling comes from the settings stylesheet (`src/theme/settings_style.py`), which targets
the object names set here ("pageTitle", "sectionTitle", "card", "hint", "value", "swatch", ...).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.i18n import t
from src.models.settings import AppSettings, SettingsStore
from src.ui.widgets.popup_combo import PopupComboBox


def make_label(text: str, name: str, *, wrap: bool = True) -> QLabel:
    """Create a translated label with a stylesheet object name.

    `name` selects the label's style in the settings stylesheet (e.g. "pageTitle", "hint").
    `wrap=False` is for short one-line labels such as titles and slider values, which should
    not reflow onto several lines.
    """
    lbl = QLabel(t(text))
    lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


class SettingsPage(QScrollArea):
    """One settings category: a title, then cards of bound controls.

    Every control writes to the store on change and re-reads its value in `sync`, so the HUD
    (lock button, dragging) and this window never disagree.

    The page is a QScrollArea so long categories scroll vertically. Inside it, `self.lay` is a
    vertical layout that always ends with a stretch; new blocks are inserted *before* that
    stretch (see `insert_block`) so content stays packed at the top. Subclasses set a `TITLE`
    class attribute, which the settings window shows in its category list.
    """

    def __init__(self, store: SettingsStore, title: str, subtitle: str = ""):
        super().__init__()
        self.store = store
        # One "refresh from settings" function per control, run by sync().
        self.bindings: list[Callable[[AppSettings], None]] = []
        # Let the inner widget follow the scroll area's width, so labels wrap instead of the
        # page growing sideways.
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        # Content always wraps to the available width, so a horizontal scrollbar is never needed.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # The scrollable content: page title, optional subtitle, then the section cards.
        body = QWidget()
        body.setObjectName("pageBody")
        self.lay = QVBoxLayout(body)
        # 12 px on the right keeps the cards clear of the vertical scrollbar; 24 px at the
        # bottom leaves room after the last card when scrolled to the end.
        self.lay.setContentsMargins(4, 0, 12, 24)
        # Spacing is added explicitly with spacers, so the layout itself adds none.
        self.lay.setSpacing(0)
        self.lay.addWidget(make_label(title, "pageTitle", wrap=False))
        if subtitle:
            self.lay.addSpacing(2)
            self.lay.addWidget(make_label(subtitle, "pageSubtitle"))
        # Trailing stretch: soaks up spare height so content stays at the top. It must remain
        # the last item; insert_block relies on that.
        self.lay.addStretch(1)
        # Layout of the card currently being filled; None until section() is called.
        self.card_lay: QVBoxLayout | None = None
        self.setWidget(body)

    # ---- structure -------------------------------------------------------------------------

    def section(self, title: str) -> None:
        """Start a new card under a small caps heading."""
        self.insert_block(self.spacer(20))
        # The heading is shown uppercase. `t(title)` translates first and make_label calls t()
        # again on the uppercased text; that second lookup finds no entry and returns the text
        # unchanged.
        self.insert_block(make_label(t(title).upper(), "sectionTitle", wrap=False))
        self.insert_block(self.spacer(8))
        # The card frame (rounded background from the stylesheet). Following add_row calls
        # put their controls inside it until the next section() starts a new card.
        card = QFrame()
        card.setObjectName("card")
        self.card_lay = QVBoxLayout(card)
        self.card_lay.setContentsMargins(16, 14, 16, 14)
        self.card_lay.setSpacing(0)
        self.insert_block(card)

    def insert_block(self, widget: QWidget) -> None:
        """Append `widget` to the page, just above the trailing stretch."""
        self.lay.insertWidget(self.lay.count() - 1, widget)

    @staticmethod
    def spacer(h: int) -> QWidget:
        """An empty widget of fixed height `h`, used as vertical spacing between blocks."""
        w = QWidget()
        w.setFixedHeight(h)
        return w

    def add_row(self, widget_or_layout, hint: str = "") -> None:
        """Add one control row to the current card, with an optional grey hint below it.

        Accepts either a single widget or a layout (for rows made of several widgets).
        """
        lay = self.card_lay
        assert lay is not None, "call section() first"
        # 14 px gap between rows, but not above the first row of a card.
        if lay.count():
            lay.addSpacing(14)
        if isinstance(widget_or_layout, QWidget):
            lay.addWidget(widget_or_layout)
        else:
            lay.addLayout(widget_or_layout)
        if hint:
            # Small gap so the hint reads as belonging to the control above it.
            lay.addSpacing(3)
            lay.addWidget(make_label(hint, "hint"))

    def sync(self, settings: AppSettings) -> None:
        """Make every control on this page show the values in `settings`.

        Called by the settings window after any store change, including ones made outside
        this window (e.g. the HUD's padlock button toggling `locked`).
        """
        for bound in self.bindings:
            bound(settings)

    # ---- controls ----------------------------------------------------------------------------
    #
    # Each builder below follows the same pattern:
    #   1. create the widget and set its initial value from `self.store.current`;
    #   2. connect its change signal to `self.store.update(<key>=<new value>)`;
    #   3. register a `bound(settings)` function that sets the widget from new settings, with
    #      signals blocked so that programmatic updates do not echo back into the store;
    #   4. lay it out with add_row.
    # `key` is always the name of an AppSettings field.

    def toggle(self, key: str, label: str, hint: str = "") -> QCheckBox:
        """Checkbox bound to the boolean setting `key`."""
        box = QCheckBox(t(label))
        box.setChecked(getattr(self.store.current, key))
        box.setCursor(Qt.CursorShape.PointingHandCursor)
        # `**{key: v}` turns the field name held in `key` into a keyword argument.
        box.toggled.connect(lambda v: self.store.update(**{key: v}))

        def bound(s: AppSettings) -> None:
            # Block signals so setting the box does not fire `toggled` and write the same
            # value straight back to the store.
            with QSignalBlocker(box):
                box.setChecked(getattr(s, key))

        self.bindings.append(bound)
        self.add_row(box, hint)
        return box

    def slider(
        self,
        key: str,
        label: str,
        lo: int,
        hi: int,
        *,
        hint: str = "",
        unit: str = "",
        scale: int = 1,
        zero_text: str = "",
    ) -> QSlider:
        """Integer slider. With `scale=100` it edits a 0..1 float stored as a fraction.

        `lo`/`hi` are in slider units (after scaling). The current value is shown at the right
        of the label as "<value><unit>", e.g. "80%" or "14 px". If `zero_text` is given, it is
        shown instead when the value is 0 (e.g. "Never", "Invisible").
        """
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        # Read-out of the current value, placed on the label row.
        value = make_label("", "value", wrap=False)

        def show(v: int) -> None:
            """Update the read-out for slider value `v`."""
            value.setText(t(zero_text) if (v == 0 and zero_text) else f"{v}{unit}")

        def read(s: AppSettings) -> int:
            """The setting's value converted to slider units (e.g. 0.8 -> 80 with scale=100)."""
            return round(getattr(s, key) * scale)

        slider.setValue(read(self.store.current))
        show(slider.value())

        def changed(v: int) -> None:
            """User moved the slider: update the read-out and save the value."""
            show(v)
            # Scaled sliders store a float fraction; unscaled ones keep the int as-is so int
            # fields are not turned into floats.
            self.store.update(**{key: v / scale if scale != 1 else v})

        slider.valueChanged.connect(changed)

        def bound(s: AppSettings) -> None:
            # Signals blocked so this does not call changed() and re-save the value; the
            # read-out is therefore refreshed by hand afterwards.
            with QSignalBlocker(slider):
                slider.setValue(read(s))
            show(slider.value())

        self.bindings.append(bound)
        # Layout: a label row ("Label ........ 80%") above the full-width slider.
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(QLabel(t(label)))
        head.addStretch(1)
        head.addWidget(value)
        box = QVBoxLayout()
        box.setSpacing(8)
        box.addLayout(head)
        box.addWidget(slider)
        self.add_row(box, hint)
        return slider

    def choice(
        self,
        key: str,
        label: str,
        options: Sequence[tuple[object, str]],
        hint: str = "",
    ) -> PopupComboBox:
        """Drop-down bound to `key`; `options` are (stored value, English display text).

        The stored value is attached to each item as its item data, so the setting gets the
        real value (a language code, a LearningMode, ...) rather than the displayed text.
        """
        combo = PopupComboBox()
        combo.setCursor(Qt.CursorShape.PointingHandCursor)
        for value, text in options:
            combo.addItem(t(text), value)

        def index_of(s: AppSettings) -> int:
            """Row of the option matching the current setting; the first row if none matches."""
            current = getattr(s, key)
            return next((i for i, (v, _) in enumerate(options) if v == current), 0)

        combo.setCurrentIndex(index_of(self.store.current))
        # Connected after the initial setCurrentIndex so building the page does not write to
        # the store.
        combo.currentIndexChanged.connect(
            lambda i: self.store.update(**{key: combo.itemData(i)})
        )

        def bound(s: AppSettings) -> None:
            # Signals blocked so selecting the row does not write it back to the store.
            with QSignalBlocker(combo):
                combo.setCurrentIndex(index_of(s))

        self.bindings.append(bound)
        # Layout: label on the left taking the spare width, combo box on the right.
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(t(label)), 1)
        row.addWidget(combo, 0)
        # A common minimum width so drop-downs line up across rows instead of each one
        # shrinking to its current text.
        combo.setMinimumWidth(190)
        self.add_row(row, hint)
        return combo

    def text_line(self, key: str, label: str, hint: str = "", *, placeholder: str = "") -> QLineEdit:
        """Single-line text bound to a string setting `key`."""
        field = QLineEdit()
        field.setPlaceholderText(t(placeholder))
        field.setText(getattr(self.store.current, key) or "")
        field.textChanged.connect(lambda text: self.store.update(**{key: text}))

        def bound(settings: AppSettings) -> None:
            with QSignalBlocker(field):
                field.setText(getattr(settings, key) or "")

        self.bindings.append(bound)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(t(label)), 1)
        row.addWidget(field, 2)
        self.add_row(row, hint)
        return field

    def swatches(
        self,
        key: str,
        label: str,
        options: Sequence[tuple[str, str]],
        hint: str = "",
    ) -> None:
        """A row of colour dots; `options` are (hex, name)."""
        buttons: list[tuple[str, QPushButton]] = []
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for hex_color, name in options:
            # Each dot is a checkable button; the checked one is the current colour (its ring
            # comes from the "swatch" rules in the stylesheet).
            btn = QPushButton()
            btn.setObjectName("swatch")
            btn.setCheckable(True)
            # The colour's name (e.g. "Anemo") appears on hover, since the dot has no text.
            btn.setToolTip(t(name))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            # Per-button stylesheet for the fill colour; the shared stylesheet provides the
            # size and shape.
            btn.setStyleSheet(f"QPushButton#swatch {{ background: {hex_color}; }}")
            # `clicked` passes a `checked` bool first, absorbed by `_`. `h=hex_color` binds the
            # colour now; a plain closure would see the loop's last colour for every button.
            btn.clicked.connect(lambda _=False, h=hex_color: self.store.update(**{key: h}))
            buttons.append((hex_color, btn))
            row.addWidget(btn)
        row.addStretch(1)

        def bound(s: AppSettings) -> None:
            # Check exactly the dot matching the saved colour. Clicking a checkable button
            # toggles it by itself, so this also corrects the state after each click. Compared
            # case-insensitively because hex colours may be saved in either case.
            for hex_color, btn in buttons:
                btn.setChecked(hex_color.lower() == getattr(s, key).lower())

        self.bindings.append(bound)
        # Unlike the other controls, the initial checked state is set by running bound once.
        bound(self.store.current)
        # Layout: label above the row of dots.
        box = QVBoxLayout()
        box.setSpacing(10)
        box.addWidget(QLabel(t(label)))
        box.addLayout(row)
        self.add_row(box, hint)

    def button(self, text: str, callback: Callable[[], None], hint: str = "", *, danger: bool = False) -> QPushButton:
        """Action button (not bound to a setting) that runs `callback` when clicked.

        `danger=True` styles it as destructive (e.g. "Reset all settings", "Turn HUD off").
        """
        btn = QPushButton(t(text))
        btn.setObjectName("danger" if danger else "secondary")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        # Wrapped in a lambda so the `checked` bool emitted by `clicked` is not passed to a
        # callback that takes no arguments.
        btn.clicked.connect(lambda: callback())
        # Trailing stretch keeps the button at its natural width, aligned left.
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(btn)
        row.addStretch(1)
        self.add_row(row, hint)
        return btn
