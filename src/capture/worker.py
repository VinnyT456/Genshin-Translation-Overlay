"""Background thread that turns game frames into finished dialogue lines.

Frames (just the dialogue strip of the game window) arrive from the capture service (main
thread) about 30 times a second. OCR is slower than that, so the worker always processes only
the newest frame and drops the rest.

Results leave through the bridge's Qt signals, which Qt delivers on the main thread:
    dialogue_text(speaker, line)  - progressive OCR while the line types out
    dialogue_ready(speaker, line) - repeated OCR reads and a short text-stability window
                                    confirmed the full line (translate this one)
    dialogue_visible(bool)        - dialogue appeared on / disappeared from screen
    capture_error(message)        - something went wrong while processing a frame
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np

from src.capture.bridge import CaptureBridge
from src.capture.dialogue import (
    Dialogue,
    DialogueArea,
    NameMemory,
    same_text,
)
from src.capture.languages import DEFAULT_LANGUAGE
from src.latest_queue import LatestQueue

# How many unreadable frames in a row before the HUD is cleared. One bad frame (a screen
# flash, the box fading between lines) should not make the text blink off and on.
MISSES_TO_HIDE = 2

# Suppress small OCR fluctuations; progressive typewriter growth is handled separately below.
RERUN_DIFF_RATIO = 0.10

# The optional thorough verification path is rate-limited. The normal live path reads every
# frame the worker can process; the capture service currently supplies frames at 20 FPS.
OCR_SAMPLE_INTERVAL_SECONDS = 0.20
# Two matching reads plus a short text pause are enough to start translation. Pixel stability
# is deliberately not part of this gate: camera motion, effects, and animated backgrounds can
# keep changing the image after the OCR text itself has stopped changing.
STABLE_OCR_READS = 2
MIN_TEXT_SETTLE_SECONDS = 0.20
SPEAKER_CONFIRMATION_READS = 2


def text_difference_ratio(left: str, right: str) -> float:
    """Return 0 for identical text and 1 for unrelated text."""
    if left == right:
        return 0.0
    if not left or not right:
        return 1.0
    return 1.0 - SequenceMatcher(None, left, right).ratio()


def stable_text_changed(previous: Dialogue | None, current: Dialogue) -> bool:
    """Check for a real word change, ignoring OCR-only spacing and punctuation jitter."""
    if previous is None or previous.speaker != current.speaker:
        return True
    old = "".join(character for character in previous.line.casefold() if character.isalnum())
    new = "".join(character for character in current.line.casefold() if character.isalnum())
    return old != new


def is_near_prefix_growth(previous: str, current: str) -> bool:
    """Recognize a growing typewriter line despite a small OCR error near its end."""
    old = " ".join(previous.split())
    new = " ".join(current.split())
    if len(new) <= len(old):
        return False
    prefix = new[: len(old) + max(4, len(old) // 8)]
    return SequenceMatcher(None, old, prefix, autojunk=False).ratio() >= 0.78


def should_update_hud(previous: Dialogue | None, new: Dialogue) -> bool:
    """Update for typewriter growth or a meaningfully different OCR result."""
    if previous is None or previous.speaker != new.speaker:
        return True
    old_line = " ".join(previous.line.casefold().split())
    new_line = " ".join(new.line.casefold().split())
    if old_line == new_line:
        return False
    if new_line.startswith(old_line) and len(new_line) > len(old_line):
        return True
    if is_near_prefix_growth(old_line, new_line):
        return True
    return text_difference_ratio(old_line, new_line) > RERUN_DIFF_RATIO


@dataclass
class WorkerStats:
    """Counters printed in the periodic status line, handy when something looks stuck."""

    frames: int = 0  # frames looked at
    ocr_runs: int = 0  # frames that actually went through OCR
    ocr_skipped: int = 0  # frames skipped because the text had not changed
    last_read: str = ""  # most recent OCR result, "speaker | line"


class DialogueWorker:
    def __init__(self, bridge: CaptureBridge) -> None:
        self.bridge = bridge
        # Holds at most one frame: a newer frame replaces one that is still waiting.
        self.frames: LatestQueue = LatestQueue()
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.run, name="dialogue-ocr", daemon=True)

        # OCR confidence threshold (0..1); the capture service keeps it in sync with Settings.
        self.min_score = 0.87
        self.stats = WorkerStats()

        # The game's text language, which decides the OCR model. Changed from the main thread
        # by `set_language`; the worker thread notices on its next frame.
        self.language = DEFAULT_LANGUAGE
        self.language_changed = False

        # Names already read, so the speaker is not recognised again on every frame.
        self.names = NameMemory()
        # Thumbnail of white subtitle text, used to measure how long the line has stayed still.
        self.last_thumbnail: np.ndarray | None = None
        self.stable_frames = 0  # identical thumbnails in a row
        self.reading_locked = False  # True after OCR has returned the same text several times
        # True after a progressive OCR of the current thumbnail; settle then locks without
        # reading the same pixels again.
        self.peeked_this_image = False
        # Keep the established quick OCR path. The optional thorough pass can cost too much time
        # while Genshin is typing a line, so translation settles from the quick read instead.
        self.final_read = False
        self.verify_seconds = 0.5
        self.visual_stable_seconds = 0.7
        self.visual_changed_at: float | None = None
        self.candidate: Dialogue | None = None  # latest OCR result, even if shorter than the line shown
        self.quick_key: tuple[str, str] | None = None  # (speaker, line) of the latest OCR candidate
        self.quick_changed_at: float | None = None  # when `quick_key` last changed
        self.same_read_count = 0  # matching OCR results in a row before translation is released
        self.last_ocr_at: float | None = None  # timestamp used by the optional thorough-read path
        self.needs_quick_read = False  # a changed thumbnail still needs its rate-limited OCR pass
        self.final_key: tuple[str, str] | None = None  # candidate already verified by a full read
        # Kept for compatibility with tests that poke at half-confirmed readings.
        self.pending: Dialogue | None = None
        # What the HUD currently shows, so the same line is not sent twice.
        self.shown: Dialogue | None = None
        # Keep the last readable speaker across frames where only the subtitle text is detected.
        self.last_speaker = ""
        self.speaker_candidate = ""
        self.speaker_candidate_count = 0
        self.ready_key: tuple[str, str] | None = None
        self.visible = False
        self.misses = 0  # unreadable frames in a row

    # ----- lifecycle (called from the main thread) -----

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.frames.replace(None)  # None wakes the thread up so it can exit
        self.thread.join(timeout=2)

    def set_language(self, language: str) -> None:
        """Read the game in another language from the next frame on."""
        if language != self.language:
            self.language = language
            self.language_changed = True

    def forget_everything(self) -> None:
        """Drop all memory of earlier frames: it was read with another language's model."""
        self.names = NameMemory()
        self.last_thumbnail = None
        self.stable_frames = 0
        self.visual_changed_at = None
        self.last_ocr_at = None
        self.needs_quick_read = False
        self.reset_final_state()
        self.reading_locked = False
        self.peeked_this_image = False
        self.pending = None
        self.candidate = None
        self.shown = None
        self.last_speaker = ""
        self.speaker_candidate = ""
        self.speaker_candidate_count = 0
        self.ready_key = None
        self.misses = 0

    def reset_final_state(self) -> None:
        """Forget the text-stability bookkeeping of the final read."""
        self.quick_key = None
        self.quick_changed_at = None
        self.same_read_count = 0
        self.final_key = None

    def submit(self, frame: np.ndarray) -> None:
        """Hand over a new frame. Only the newest matters, so an older waiting one is dropped."""
        self.frames.replace(frame)

    # ----- the worker thread -----

    def run(self) -> None:
        while not self.stopping.is_set():
            frame = self.frames.get()
            if frame is None:
                break
            try:
                self.process(frame)
            except Exception as exc:  # keep the thread alive whatever one frame does
                self.emit("capture_error", str(exc))

    def process(self, strip: np.ndarray) -> None:
        """Handle one frame. `strip` is just the dialogue part of the window (`cut_strip`)."""
        self.stats.frames += 1
        if self.language_changed:
            # Names, the unchanged-text check and half-confirmed readings all came from the
            # old language's model. Start again, so the line on screen is read afresh.
            self.language_changed = False
            self.forget_everything()
        language = self.language  # one value for the whole frame, even if it changes meanwhile
        area = DialogueArea.from_strip(strip)

        # 1. Cheap check first: if no white subtitle pixels are present, there is nothing to read.
        if not area.could_hold_dialogue():
            self.last_thumbnail = None
            self.stable_frames = 0
            self.visual_changed_at = None
            self.needs_quick_read = False
            self.peeked_this_image = False
            self.count_miss()
            return

        # The default path reads every available frame and settles from the OCR text itself.
        # Do not make camera/background pixels a requirement for updating or translating text.
        if not self.final_read:
            self.needs_quick_read = False
            self.read_and_show(area, language, settled=False)
            self.maybe_settle_quick_read()
            return

        # Keep the pixel-stability check only for the optional thorough verification path.
        thumbnail = area.thumbnail()

        # Track whether the subtitle image changed for the optional thorough-read verifier.
        if same_text(self.last_thumbnail, thumbnail):
            self.stable_frames += 1
            if self.final_read:
                self.stats.ocr_skipped += 1
                key = None if self.candidate is None else (self.candidate.speaker, self.candidate.line)
                if key == self.final_key and not self.needs_quick_read:
                    return
                if not self.ocr_sample_due():
                    return
                self.needs_quick_read = False
                self.read_and_show(area, language, settled=False)
                self.maybe_finalize(area, language)
                return
        else:
            # A new white subtitle pixel restarts the settle clock; do not let the animated
            # gold continue marker wake OCR because the thumbnail is white-text only.
            self.last_thumbnail = thumbnail
            self.visual_changed_at = time.monotonic()
            self.needs_quick_read = True
            self.stable_frames = 0
            self.reading_locked = False
            self.peeked_this_image = False
            self.pending = None

        if not self.ocr_sample_due():
            self.stats.ocr_skipped += 1
            return
        self.needs_quick_read = False
        self.read_and_show(area, language, settled=False)
        self.maybe_finalize(area, language)

    def maybe_settle_quick_read(self) -> None:
        """Release translation when OCR repeats the same text and then pauses briefly."""
        if (
            self.final_read
            or self.candidate is None
            or self.same_read_count < STABLE_OCR_READS
            or self.quick_changed_at is None
            or time.monotonic() - self.quick_changed_at < MIN_TEXT_SETTLE_SECONDS
            or self.shown is None
        ):
            return
        # Progressive OCR is conservative so one bad frame cannot replace a good line. Once the
        # candidate itself has repeated and paused, promote a real word change even if it fell
        # below the progressive similarity threshold; otherwise translation could settle the
        # older HUD line while OCR had already moved on to a short new line.
        if stable_text_changed(self.shown, self.candidate):
            self.shown = self.candidate
            self.emit("dialogue_text", self.shown.speaker, self.shown.line)
        self.emit_ready(self.shown.speaker, self.shown.line)

    def ocr_sample_due(self) -> bool:
        """Rate-limit the optional thorough-read mode."""
        return (
            self.last_ocr_at is None
            or time.monotonic() - self.last_ocr_at >= OCR_SAMPLE_INTERVAL_SECONDS
        )

    def shown_key(self) -> tuple[str, str] | None:
        """Identity of the line the HUD shows now (None when it shows nothing)."""
        return None if self.shown is None else (self.shown.speaker, self.shown.line)

    def maybe_finalize(self, area: DialogueArea, language: str) -> None:
        """Verify the latest OCR candidate after it has stayed unchanged for a short wait.

        The candidate is separate from the displayed line so shorter new dialogue can settle.
        Several identical quick reads are required before the full-row confirmation is tried.
        """
        candidate = self.candidate
        key = None if candidate is None else (candidate.speaker, candidate.line)
        now = time.monotonic()
        if (
            key is None
            or key == self.final_key
            or self.quick_changed_at is None
            or self.same_read_count < STABLE_OCR_READS
            or self.visual_changed_at is None
        ):
            return
        if (
            now - self.quick_changed_at < self.verify_seconds
            or now - self.visual_changed_at < self.visual_stable_seconds
        ):
            return
        self.stats.ocr_runs += 1
        self.last_ocr_at = now
        final = area.read(self.min_score, self.names, language, thorough=True)
        if final is None:
            self.stats.last_read = "<no subtitle text>"
            # Don't mark a partial quick read as finished just because the full-row pass failed.
            # Keep polling and retry the thorough read at a bounded interval instead.
            self.quick_changed_at = now
            return
        final = self.reuse_last_speaker(final)
        self.stats.last_read = f"{final.speaker} | {final.line}"
        self.misses = 0

        # A quick pass can contain more of the current line than the thorough crops. Keep that
        # longer result when both reads belong to the same candidate.
        if (
            candidate is not None
            and candidate.speaker == final.speaker
            and len(candidate.line.strip()) > len(final.line.strip())
        ):
            final = candidate
        self.publish_final(final)
        self.final_key = key

    def publish_final(self, final: Dialogue | None) -> None:
        """Show the final reading if it differs from the HUD, then unlock translation."""
        if final is None:
            return
        if final != self.shown:
            self.shown = final
            self.emit("dialogue_text", final.speaker, final.line)
        self.emit_ready(final.speaker, final.line)
        self.set_visible(True)

    def emit_ready(self, speaker: str, line: str) -> None:
        """Notify translation once for each settled line, even if the mask jitters afterward."""
        key = (speaker, line)
        if key == self.ready_key:
            return
        self.ready_key = key
        self.emit("dialogue_ready", speaker, line)

    def read_and_show(self, area: DialogueArea, language: str, *, settled: bool) -> None:
        """Run OCR once on `area` and push a usable reading to the HUD."""
        self.stats.ocr_runs += 1
        self.last_ocr_at = time.monotonic()
        self.peeked_this_image = True
        dialogue = area.read(self.min_score, self.names, language)
        if dialogue is None:
            self.stats.last_read = "<no subtitle text>"
            self.candidate = None
            self.reset_final_state()
            return  # keep the previous line on screen; wait until the image changes
        dialogue = self.reuse_last_speaker(dialogue)
        self.stats.last_read = f"{dialogue.speaker} | {dialogue.line}"
        self.misses = 0
        self.candidate = dialogue
        key = (dialogue.speaker, dialogue.line)
        if key == self.quick_key:
            self.same_read_count += 1
        else:
            self.quick_key = key
            self.quick_changed_at = self.last_ocr_at
            self.same_read_count = 1
            self.final_key = None
        self.show(dialogue, settled=settled)

    def reuse_last_speaker(self, dialogue: Dialogue) -> Dialogue:
        """Confirm new speaker reads across frames; otherwise reuse the current speaker."""
        if dialogue.speaker.strip():
            if dialogue.speaker == self.last_speaker:
                self.speaker_candidate = ""
                self.speaker_candidate_count = 0
                return dialogue
            elif dialogue.speaker == self.speaker_candidate:
                self.speaker_candidate_count += 1
            else:
                self.speaker_candidate = dialogue.speaker
                self.speaker_candidate_count = 1

            if self.speaker_candidate_count >= SPEAKER_CONFIRMATION_READS:
                self.last_speaker = self.speaker_candidate
                self.speaker_candidate = ""
                self.speaker_candidate_count = 0
                return Dialogue(speaker=self.last_speaker, line=dialogue.line)
            return Dialogue(speaker=self.last_speaker, line=dialogue.line)
        elif self.last_speaker:
            return Dialogue(speaker=self.last_speaker, line=dialogue.line)
        return dialogue

    def show(self, dialogue: Dialogue, *, settled: bool) -> None:
        """Send a line to the HUD when it is growth / a new line; unlock translation on settle."""
        if should_update_hud(self.shown, dialogue):
            self.shown = dialogue
            self.emit("dialogue_text", dialogue.speaker, dialogue.line)
        if settled and self.shown is not None:
            self.emit_ready(self.shown.speaker, self.shown.line)
        self.set_visible(True)

    def count_miss(self) -> None:
        """This frame had no dialogue pixels; clear the HUD after a few in a row."""
        self.pending = None
        self.reading_locked = False
        self.peeked_this_image = False
        self.misses += 1
        if self.misses >= MISSES_TO_HIDE:
            self.shown = None  # so the same line shows again if that dialogue reopens
            self.candidate = None
            self.last_speaker = ""
            self.speaker_candidate = ""
            self.speaker_candidate_count = 0
            self.ready_key = None
            self.last_ocr_at = None
            self.needs_quick_read = False
            self.reset_final_state()
            self.set_visible(False)

    def set_visible(self, visible: bool) -> None:
        if visible != self.visible:
            self.visible = visible
            self.emit("dialogue_visible", visible)

    def emit(self, signal_name: str, *args) -> None:
        if self.stopping.is_set():
            return
        try:
            getattr(self.bridge, signal_name).emit(*args)
        except RuntimeError:  # Qt already deleted the bridge: the app is shutting down
            self.stopping.set()
