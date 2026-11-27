"""Small helper shared by the widgets that rebuild their contents for every new line."""

from PyQt6.QtWidgets import QLayout


def clear_layout(layout: QLayout) -> None:
    """Remove every item from `layout` and delete the widgets (stretches and spacers just go)."""
    while layout.count():
        item = layout.takeAt(0)
        if widget := item.widget():
            # Hidden first: deleteLater() only deletes on the next event-loop pass, and until
            # then the old widget would be painted underneath the new ones.
            widget.hide()
            widget.deleteLater()
