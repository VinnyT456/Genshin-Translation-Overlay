"""When the HUD is shown: only while the Genshin window is on screen and in front."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from src.macos.game_window import GameWindow  # noqa: E402
from src.models.settings import AppSettings, SettingsStore  # noqa: E402
from src.ui.overlay import dock as dock_module  # noqa: E402
from src.ui.overlay.dock import GameDock  # noqa: E402


class FakeStore(SettingsStore):
    def __init__(self, **changes):
        self.current = AppSettings(**changes)
        self.listeners = []


class FakeOverlay:
    """Records what the dock tells the HUD."""

    def __init__(self):
        self.visible = None
        self.docked = []

    def set_game_visible(self, visible):
        self.visible = visible

    def apply_dock(self, rect):
        self.docked.append(rect)


class FakeGame:
    """Stands in for macOS: whether Genshin runs, where its window is, and who is in front."""

    def __init__(self, monkeypatch):
        self.running = True
        self.on_screen = True
        self.focused = True
        monkeypatch.setattr(dock_module, "get_genshin_pid", lambda: 123 if self.running else None)
        monkeypatch.setattr(dock_module, "genshin_is_focused", lambda pid: self.focused)
        monkeypatch.setattr(dock_module, "find_game_window", self.find_window)

    def find_window(self, pid):
        return GameWindow(id=1, x=0, y=0, width=1600, height=900, title="Genshin Impact", on_screen=self.on_screen)


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def make_dock(monkeypatch, **settings):
    game = FakeGame(monkeypatch)
    overlay = FakeOverlay()
    return GameDock(overlay, FakeStore(**settings)), overlay, game


def test_visible_and_docked_while_the_game_is_in_front(monkeypatch):
    dock, overlay, game = make_dock(monkeypatch)
    dock.sync()
    assert overlay.visible is True
    assert len(overlay.docked) == 1


def test_hidden_when_another_app_is_in_front(monkeypatch):
    dock, overlay, game = make_dock(monkeypatch)
    game.focused = False
    dock.sync()
    assert overlay.visible is False


def test_hidden_when_the_game_is_minimized_even_if_it_is_still_frontmost(monkeypatch):
    dock, overlay, game = make_dock(monkeypatch)
    game.on_screen = False  # minimized; macOS still reports the app as active
    game.focused = True
    dock.sync()
    assert overlay.visible is False


def test_minimized_game_hides_the_hud_even_with_focus_check_turned_off(monkeypatch):
    dock, overlay, game = make_dock(monkeypatch, show_only_when_focused=False)
    game.on_screen = False
    dock.sync()
    assert overlay.visible is False


def test_hud_comes_back_when_the_game_is_restored(monkeypatch):
    dock, overlay, game = make_dock(monkeypatch)
    game.on_screen = False
    dock.sync()
    game.on_screen = True
    dock.sync()
    assert overlay.visible is True


def test_hidden_when_the_game_quits(monkeypatch):
    dock, overlay, game = make_dock(monkeypatch)
    dock.sync()
    game.running = False
    dock.ticks = 0  # make the next sync look the game process up again
    dock.sync()
    assert overlay.visible is False
