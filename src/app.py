"""Application entry point: command line, the Qt app, and wiring the HUD to capture.

    run.py                  HUD + live capture
    run.py --demo           HUD with sample dialogue, no capture
    run.py --print-size     where the HUD would dock on the current game window
    run.py --check-capture  diagnose game-window capture
"""

from __future__ import annotations

import argparse
import sys

if sys.platform == "win32":
    # Keep Win32 window rectangles in physical pixels; the docking layer maps them back to
    # Qt's per-monitor logical coordinates. This must happen before Qt initializes.
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PMv2
    except (AttributeError, OSError):
        pass

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QGuiApplication
from PyQt6.QtWidgets import QApplication

from src.branding import APP_NAME
from src.log import log
from src.models.settings import SettingsStore
from src.paths import CACHE_DIR
from src.services.journal import Journal
from src.services.lexicon import Lexicon
from src.services.live import LiveDialogue
from src.services.ocr_dialogue import idle_dialogue, preview_dialogue
from src.services.speech import Speech
from src.services.translation.config import TranslationConfig
from src.services.translation.worker import TranslationWorker
from src.theme.fonts import UI_FONT
from src.theme.global_style import global_stylesheet
from src.ui.widgets.icons import app_icon, app_icon_pixmap

# What each capture state means, printed when the state changes.
CAPTURE_STATE_HELP = {
    "no_permission": "macOS is refusing Screen Recording for the app that launched this "
    "(Cursor or Terminal). Allow it in System Settings > Privacy & Security > Screen & "
    "System Audio Recording, then quit and reopen that app. Details: run.py --check-capture",
    "no_game": "Genshin Impact is not running. Waiting for it to start...",
    "no_window": "No visible Genshin window. Restore the game and make sure its window is at "
    "least 400×300.",
    "starting": "Connecting to the Genshin window...",
    "live": "Receiving frames from Genshin.",
    "stalled": "No recent frames from Genshin. Restore the game window and check capture with: "
        "run.py --check-capture",
    "no_backend": "Native game-window capture is unavailable. Reinstall the app dependencies, then restart.",
}


def apply_app_icon(app: QApplication) -> None:
    """Set the gilt-star logo on the app (window chrome) and the macOS Dock when possible."""
    icon = app_icon()
    app.setWindowIcon(icon)
    # Persist a PNG so AppKit (and packaging later) can load a real file path.
    path = CACHE_DIR / "app_icon.png"
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        # Always rewrite: the art is cheap to paint, and avoids a stale centred/off-centre PNG.
        app_icon_pixmap(512).save(str(path), "PNG")
        from AppKit import NSApplication, NSImage

        ns_image = NSImage.alloc().initWithContentsOfFile_(str(path))
        if ns_image is not None:
            NSApplication.sharedApplication().setApplicationIconImage_(ns_image)
    except Exception:
        pass  # still have the Qt window icon


def create_app() -> QApplication:
    # Keep fractional display scaling exact instead of rounding it to whole numbers.
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("TeyvatLingua")
    # The HUD is a Tool window, which Qt does not count as an open window. Without this,
    # closing Settings (the only normal window) would quit the whole app.
    app.setQuitOnLastWindowClosed(False)
    apply_app_icon(app)

    font = QFont()
    font.setFamilies([family.strip().strip('"') for family in UI_FONT.split(",")[:4]])
    font.setPointSize(13)
    app.setFont(font)
    app.setStyle("Fusion")
    app.setStyleSheet(global_stylesheet())  # set once here; widgets do not restyle themselves
    app.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
    return app


def print_layout() -> int:
    """`--print-size`: report the game window and where the HUD would dock."""
    from src.platforms import get_genshin_pid
    from src.platforms.geometry import game_rect_for_pid, hud_rect_for_game

    create_app()  # Qt geometry types need an application object
    pid = get_genshin_pid()
    if pid is None:
        print("Genshin Impact is not running.", file=sys.stderr)
        return 1
    game = game_rect_for_pid(pid)
    if game is None:
        print("Genshin has no capturable window (minimized?).", file=sys.stderr)
        return 1
    hud = hud_rect_for_game(game)
    print(f"Genshin window: {game.width()}×{game.height()} at ({game.x()}, {game.y()})")
    print(f"HUD slot:       {hud.width()}×{hud.height()} at ({hud.x()}, {hud.y()})")
    return 0


def start_hud(app: QApplication, store: SettingsStore, live: LiveDialogue | None):
    """Create the HUD and dock it to the game.

    With `live`, the HUD starts empty and is filled by OCR. Without it (--demo), it shows a
    fixed sample line.
    """
    from src.ui.overlay.dock import GameDock
    from src.ui.overlay.window import OverlayWindow

    # The journal (saved words, flashcards) and the Chinese voice are shared by the HUD, the
    # dictionary card and the journal window. The Qt parent keeps the C++ objects alive; the
    # attributes keep the Python wrappers alive.
    app.journal = Journal(parent=app)
    app.speech = Speech(parent=app)
    app.aboutToQuit.connect(app.speech.stop)

    if live is not None:
        window = OverlayWindow(idle_dialogue(), live.lexicon, store, journal=app.journal, speech=app.speech)
        window.attach_live(live)
    else:
        window = OverlayWindow(
            preview_dialogue(), Lexicon(), store, journal=app.journal, speech=app.speech
        )

    if live is not None:
        # Offline translation. The model loads on its own thread; if the selected route has not
        # been prepared, the HUD says so and everything else keeps working.
        app.translator = TranslationWorker(
            TranslationConfig.from_settings(store.current),
            parent=app,
            settings=store.current,
        )
        store.subscribe(lambda settings: app.translator.configure(settings))
        app.aboutToQuit.connect(app.translator.stop)
        window.attach_translation(app.translator)

    dock = GameDock(window, store, parent=app)
    dock.sync()
    if dock.pid is None:
        # No game yet: park the HUD in the screen's top-right corner until it starts.
        corner = QGuiApplication.primaryScreen().availableGeometry().topRight()
        window.move(corner.x() - window.width() - 24, corner.y() + 24)
        log("hud", "Genshin is not running; the HUD will dock once it starts.")
    window.show()
    dock.start()
    return window


def start_capture(app: QApplication, store: SettingsStore, window) -> None:
    """Start capturing Genshin and send what is read to the HUD."""
    from src.capture.service import CaptureService

    capture = CaptureService(parent=app)
    # The Qt parent keeps the C++ object alive, but not the Python wrapper. Without a Python
    # reference the service is garbage-collected and capture silently stops after one frame.
    app.capture_service = capture

    # Keep the OCR threshold in sync with Settings > Capture.
    capture.set_min_score(store.current.ocr_confidence / 100)
    store.subscribe(lambda settings: capture.set_min_score(settings.ocr_confidence / 100))
    # Keep the OCR model in sync with the game language (HUD language button, Settings).
    capture.set_language(store.current.source_language)
    store.subscribe(lambda settings: capture.set_language(settings.source_language))

    bridge = capture.bridge

    # Console output, so problems are visible without opening the HUD.
    bridge.capture_state.connect(lambda state: log("capture", CAPTURE_STATE_HELP.get(state, state)))
    bridge.capture_error.connect(lambda message: log("capture", f"error: {message}"))
    bridge.dialogue_visible.connect(
        lambda visible: log("capture", "dialogue on screen" if visible else "dialogue closed")
    )
    bridge.dialogue_text.connect(lambda speaker, line: log("ocr", f"{speaker} | {line}"))
    bridge.dialogue_ready.connect(lambda speaker, line: log("ocr", f"settled | {speaker} | {line}"))

    # The HUD itself.
    bridge.capture_state.connect(window.set_capture_state)
    bridge.ocr_ready.connect(window.set_ocr_ready)
    bridge.dialogue_visible.connect(window.set_dialogue_visible)
    bridge.dialogue_text.connect(window.show_live_dialogue)  # progressive OCR text
    bridge.dialogue_ready.connect(window.translate_settled_dialogue)  # translate after OCR settles
    # Capture starts with OCR loading; reflect that before the first ready signal.
    window.set_ocr_ready(False)

    app.aboutToQuit.connect(capture.stop)
    capture.start()  # after connecting, so the first state change is not missed


def focus_game() -> None:
    """Bring Genshin to the front, so the HUD (shown only while the game is in front) appears."""
    from src.platforms import focus_genshin, get_genshin_pid

    pid = get_genshin_pid()
    if pid is not None:
        focus_genshin(pid)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="genshin-dialogue-translator", description=APP_NAME)
    parser.add_argument("--demo", action="store_true", help="HUD with sample dialogue, no capture")
    parser.add_argument("--print-size", action="store_true", help="print window and HUD geometry")
    parser.add_argument(
        "--check-capture",
        action="store_true",
        help="diagnose game-window capture (needs Genshin running)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.check_capture:
        from src.platforms.diagnostics import check_capture

        return check_capture()
    if args.print_size:
        return print_layout()

    app = create_app()
    store = SettingsStore()

    if args.demo:
        start_hud(app, store, live=None)
        log("hud", "Demo HUD (no capture).")
        return app.exec()

    # The dictionary loads in the background; the HUD rebuilds the line once it is ready.
    live = LiveDialogue(store, parent=app)
    live.start()
    app.aboutToQuit.connect(live.stop)

    window = start_hud(app, store, live)
    # Show the HUD first; kick off capture + the translation model on the next event-loop
    # tick so the first paint is not fighting disk/CPU with those loads. Each selected model
    # family warms on its own worker, so downloads overlap instead of serializing startup.
    def after_first_paint() -> None:
        start_capture(app, store, window)
        from src.services.speech import prefetch_model_async

        settings = store.current
        voice_language = (
            settings.source_language
            if settings.tts_read_original or not settings.translation_enabled
            else settings.translation_target_language
        )
        prefetch_model_async(voice_language)
        if store.current.translation_enabled:
            from src.services.translation.pairs import prefetch_translation_route

            prefetch_translation_route(
                settings.source_language,
                settings.translation_target_language,
            )
            window.ensure_translator_started()

    QTimer.singleShot(0, after_first_paint)
    focus_game()
    return app.exec()
