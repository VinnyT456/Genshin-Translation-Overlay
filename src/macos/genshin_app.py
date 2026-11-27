"""Find, focus and query the running Genshin Impact application."""

from __future__ import annotations

from AppKit import (
    NSApplicationActivateIgnoringOtherApps,
    NSRunningApplication,
    NSWorkspace,
    NSWorkspaceOpenConfiguration,
)

# Words that identify the game in an app name, window title or bundle id. "yuanshen" and
# "原神" cover the Chinese client.
GENSHIN_NAMES = ("genshin", "yuanshen", "原神")

# NSRunningApplication.activationPolicy() value for ordinary apps with a Dock icon.
REGULAR_APP = 0


def contains_genshin(text: str | None) -> bool:
    return bool(text) and any(name in text.lower() for name in GENSHIN_NAMES)


def is_genshin(app) -> bool:
    if app.activationPolicy() != REGULAR_APP:  # skip helpers and background agents
        return False
    return contains_genshin(app.localizedName()) or contains_genshin(app.bundleIdentifier())


def get_genshin_pid() -> int | None:
    """Process id of the running game, or None. Prefers the instance that is in front."""
    apps = [app for app in NSWorkspace.sharedWorkspace().runningApplications() if is_genshin(app)]
    if not apps:
        return None
    active = [app for app in apps if app.isActive()]
    return (active or apps)[0].processIdentifier()


def focus_genshin(pid: int) -> bool:
    """Bring Genshin to the front. Returns False if the process is gone."""
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return False
    if app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps) and app.isActive():
        return True

    # macOS 14+ ignores activation requests from a background process. Asking
    # LaunchServices to "open" the already running app brings it forward instead.
    url = app.bundleURL()
    if url is None:
        return False
    config = NSWorkspaceOpenConfiguration.configuration()
    config.setActivates_(True)
    NSWorkspace.sharedWorkspace().openApplicationAtURL_configuration_completionHandler_(
        url, config, None
    )
    return True


def genshin_is_focused(pid: int) -> bool:
    """True when the game is the frontmost app (the one receiving keyboard input)."""
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return False
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    return bool(app.isActive()) or (front is not None and front.processIdentifier() == pid)
