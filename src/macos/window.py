"""AppKit tweaks for the Qt HUD window (native shadow, Spaces, mouse pass-through)."""

from __future__ import annotations


def ns_window(widget):
    """The widget's NSWindow, or None before it is shown or on a non-Cocoa platform."""
    from PyQt6.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "cocoa" or not widget.isVisible():
        return None
    try:
        import objc

        view = objc.objc_object(c_void_p=int(widget.winId()))
        return view.window()
    except Exception:
        return None


def configure_overlay(widget) -> None:
    """Native shadow, and visible over a fullscreen Genshin on any Space."""
    win = ns_window(widget)
    if win is None:
        return
    import AppKit

    win.setHasShadow_(True)
    win.setCollectionBehavior_(
        AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
        | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
        | AppKit.NSWindowCollectionBehaviorStationary
        | AppKit.NSWindowCollectionBehaviorIgnoresCycle
    )
    # Above a fullscreen game and other floating windows, but below menus and system UI.
    win.setLevel_(AppKit.NSStatusWindowLevel)
    win.setHidesOnDeactivate_(False)


def order_front(widget) -> None:
    """Put the HUD above Genshin without activating our app (which would steal focus)."""
    win = ns_window(widget)
    if win is not None:
        win.orderFrontRegardless()


def invalidate_shadow(widget) -> None:
    """The native shadow is traced from window alpha; retrace after size or content changes."""
    win = ns_window(widget)
    if win is not None:
        win.invalidateShadow()


def set_ignores_mouse(widget, ignore: bool) -> bool:
    win = ns_window(widget)
    if win is None:
        return False
    win.setIgnoresMouseEvents_(ignore)
    return True
