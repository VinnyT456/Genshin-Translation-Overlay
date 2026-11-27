"""Dialogue capture: a line is only shown when OCR finds both a speaker and the line."""

import cv2
import numpy as np
import pytest

from src.capture import dialogue as dialogue_module
from src.capture.dialogue import (
    Dialogue,
    DialogueArea,
    NameMemory,
    cut_strip,
    find_lines,
    is_speaker_name,
    strip_region,
)
from src.capture.ocr import Recognised
from src.capture.worker import MISSES_TO_HIDE, DialogueWorker

GOLD_BGR = (60, 200, 240)
WHITE_BGR = (255, 255, 255)


def game_frame(speaker: str = "Paimon", line: str = "Hello traveler", height: int = 870) -> np.ndarray:
    """A black frame with a gold name and a white line where Genshin draws dialogue."""
    width = int(height * 1350 / 870)
    frame = np.zeros((height, width, 3), np.uint8)
    scale = height / 870
    if speaker:
        cv2.putText(frame, speaker, (int(560 * scale), int(690 * scale)), cv2.FONT_HERSHEY_SIMPLEX, 1.1 * scale, GOLD_BGR, 3)
    if line:
        cv2.putText(frame, line, (int(420 * scale), int(760 * scale)), cv2.FONT_HERSHEY_SIMPLEX, 1.1 * scale, WHITE_BGR, 2)
    return frame


class FakeSignal:
    def __init__(self, log, name):
        self.log, self.name = log, name

    def emit(self, *args):
        self.log.append((self.name, *args))


class FakeBridge:
    """Records emitted signals instead of going through Qt."""

    def __init__(self):
        self.log = []
        for name in (
            "dialogue_visible",
            "dialogue_text",
            "dialogue_ready",
            "capture_error",
            "capture_state",
        ):
            setattr(self, name, FakeSignal(self.log, name))


# ----- the colour pre-check -----


def test_frame_with_gold_and_white_text_could_hold_dialogue():
    assert DialogueArea.from_frame(game_frame()).could_hold_dialogue()


@pytest.mark.parametrize("speaker, line", [("", "Hello traveler"), ("Paimon", ""), ("", "")])
def test_frame_missing_a_colour_is_skipped_without_ocr(speaker, line):
    assert not DialogueArea.from_frame(game_frame(speaker, line)).could_hold_dialogue()


def test_retina_sized_frame_is_normalised():
    small = DialogueArea.from_frame(game_frame(height=870))
    large = DialogueArea.from_frame(game_frame(height=1740))
    # The scale is worked out from the strip, so rounding may leave a pixel or two of difference.
    assert abs(small.gold.shape[0] - large.gold.shape[0]) <= 2
    assert abs(small.gold.shape[1] - large.gold.shape[1]) <= 3


# ----- finding lines and splitting them into speaker and text -----


class FakeOcr:
    """Stands in for the OCR model: hands out the given texts, one per cropped line, in order.

    The speaker crops are read first, then the spoken ones (see `DialogueArea.read`).
    """

    def __init__(self, monkeypatch, texts, score=0.99):
        self.texts, self.score = list(texts), score
        self.calls = 0  # how often OCR was asked
        self.images_read = 0  # how many cropped lines it was asked to read in total
        self.languages = []  # the language of each request
        monkeypatch.setattr(dialogue_module.ocr, "recognise", self.recognise)

    def recognise(self, lines, language="zh-Hans"):
        self.languages.append(language)
        self.calls += 1
        self.images_read += len(lines)
        assert len(lines) <= len(self.texts), "OCR asked to read more lines than the test expects"
        return [Recognised(self.texts.pop(0), self.score) for _ in lines]


def test_gold_line_is_the_speaker_and_white_line_is_the_text(monkeypatch):
    FakeOcr(monkeypatch, ["Paimon", "Hello traveler"])  # gold crops come first
    area = DialogueArea.from_frame(game_frame())
    assert area.read(0.9) == Dialogue(speaker="Paimon", line="Hello traveler")


def test_find_lines_locates_each_colour_line():
    area = DialogueArea.from_frame(game_frame())
    assert len(find_lines(area.gold, 3)) == 1
    assert len(find_lines(area.white, 4)) == 1


def test_no_gold_line_means_no_ocr_at_all(monkeypatch):
    fake = FakeOcr(monkeypatch, [])
    area = DialogueArea.from_frame(game_frame(speaker=""))
    assert area.read(0.9) is None
    assert fake.calls == 0


def test_no_white_line_means_no_ocr_at_all(monkeypatch):
    fake = FakeOcr(monkeypatch, [])
    area = DialogueArea.from_frame(game_frame(line=""))
    assert area.read(0.9) is None
    assert fake.calls == 0


def test_low_confidence_reading_is_dropped(monkeypatch):
    FakeOcr(monkeypatch, ["Paimon", "Hello traveler"], score=0.5)
    assert DialogueArea.from_frame(game_frame()).read(0.9) is None


# ----- remembering the speaker between frames -----


def test_a_known_speaker_is_not_read_again(monkeypatch):
    fake = FakeOcr(monkeypatch, ["Paimon", "Hello", "Hello again"])
    names = NameMemory()
    frame = DialogueArea.from_frame(game_frame())
    assert frame.read(0.9, names) == Dialogue("Paimon", "Hello")
    assert fake.images_read == 2  # speaker and line
    assert frame.read(0.9, names) == Dialogue("Paimon", "Hello again")
    assert fake.images_read == 3  # only the line: the name came from memory


def test_a_different_speaker_is_read(monkeypatch):
    fake = FakeOcr(monkeypatch, ["Paimon", "Hello", "Amber", "Hi there"])
    names = NameMemory()
    assert DialogueArea.from_frame(game_frame("Paimon")).read(0.9, names) == Dialogue("Paimon", "Hello")
    assert DialogueArea.from_frame(game_frame("Amber")).read(0.9, names) == Dialogue("Amber", "Hi there")
    assert fake.images_read == 4


def test_a_badly_read_speaker_is_not_remembered(monkeypatch):
    FakeOcr(monkeypatch, ["50", "Hello", "Paimon", "Hello"])
    names = NameMemory()
    frame = DialogueArea.from_frame(game_frame())
    assert frame.read(0.9, names) is None  # "50" is not a name
    assert frame.read(0.9, names) == Dialogue("Paimon", "Hello")  # read afresh, "50" was not kept


# ----- the dialogue strip -----


def test_strip_region_matches_the_strip_cut_from_a_full_frame():
    frame = game_frame()  # 1350 x 870
    strip = cut_strip(frame)
    x, y, width, height = strip_region(0, 0, 1350, 870)
    assert (round(x), round(width)) == (162, 1026)
    assert strip.shape[1] == round(width)
    assert abs(strip.shape[0] - height) < 1.5
    assert abs(y - 652.5) < 0.01


def test_strip_region_follows_the_window_position():
    x, y, _, _ = strip_region(100, 50, 1350, 870)
    assert x == pytest.approx(262)
    assert y == pytest.approx(702.5)


def test_masks_from_a_strip_match_masks_from_a_frame():
    frame = game_frame()
    from_frame = DialogueArea.from_frame(frame)
    from_strip = DialogueArea.from_strip(cut_strip(frame))
    assert np.array_equal(from_frame.gold, from_strip.gold)
    assert np.array_equal(from_frame.white, from_strip.white)


# ----- what counts as a speaker name -----


@pytest.mark.parametrize("text", ["50", "1,200", "12/30", "２０", "Lv.50", "lv 7", "..."])
def test_numbers_are_not_speaker_names(text):
    assert not is_speaker_name(text)


@pytest.mark.parametrize("text", ["派蒙", "Paimon", "布兰琪「蒙德百货」售货员", "NPC 2", "Lvyou"])
def test_names_are_speaker_names(text):
    assert is_speaker_name(text)


def test_dialogue_with_a_numeric_speaker_is_ignored(monkeypatch):
    FakeOcr(monkeypatch, ["50", "Hello traveler"])
    assert DialogueArea.from_frame(game_frame()).read(0.9) is None


# ----- the worker: when lines are shown and cleared -----


def worker_with_readings(monkeypatch, readings):
    """A worker whose OCR returns `readings` one after another (None = nothing found)."""
    queue = list(readings)
    monkeypatch.setattr(DialogueArea, "read", lambda self, min_score, names=None, language="zh-Hans": queue.pop(0))
    bridge = FakeBridge()
    worker = DialogueWorker(bridge)
    worker.final_read = False  # these tests cover the quick reads; see the final-read tests below
    return worker, bridge.log


def feed(worker, frames):
    """Send full game frames through the worker, which expects just the dialogue strip."""
    for frame in frames:
        worker.process(cut_strip(frame))


def test_line_is_shown_once_two_reads_agree(monkeypatch):
    hello = Dialogue("Paimon", "Hello")
    worker, log = worker_with_readings(monkeypatch, [hello, hello, hello])
    # First frame OCR's the partial; later identical frames settle-lock without a second read
    # when the progressive peek already covered this image.
    final = game_frame(line="Hello")
    feed(worker, [game_frame(line="Hel"), final, final, final])
    assert ("dialogue_text", "Paimon", "Hello") in log
    assert ("dialogue_visible", True) in log


def test_partial_line_is_shown_while_typing(monkeypatch):
    """Typewriter frames OCR as they arrive so the HUD grows with the on-screen text."""
    readings = [Dialogue("Paimon", "He"), Dialogue("Paimon", "Hell"), Dialogue("Paimon", "Hello")]
    worker, log = worker_with_readings(monkeypatch, readings)
    feed(worker, [game_frame(line="He"), game_frame(line="Hell"), game_frame(line="Hello")])
    assert [entry for entry in log if entry[0] == "dialogue_text"] == [
        ("dialogue_text", "Paimon", "He"),
        ("dialogue_text", "Paimon", "Hell"),
        ("dialogue_text", "Paimon", "Hello"),
    ]
    # Still typing (pixels keep changing) — do not unlock translation yet.
    assert not [entry for entry in log if entry[0] == "dialogue_ready"]


def test_line_is_shown_when_text_stops_changing(monkeypatch):
    worker, log = worker_with_readings(monkeypatch, [Dialogue("Paimon", "Hello")])
    frame = game_frame(line="Hello")
    # Frame 1 progressive OCR; settle reuses that reading (no second OCR on the same pixels).
    feed(worker, [frame, frame, frame])
    assert ("dialogue_text", "Paimon", "Hello") in log
    assert ("dialogue_ready", "Paimon", "Hello") in log
    assert worker.stats.ocr_runs == 1 and worker.stats.ocr_skipped == 2


def test_hud_clears_after_dialogue_disappears(monkeypatch):
    hello = Dialogue("Paimon", "Hello")
    worker, log = worker_with_readings(monkeypatch, [hello, hello, hello])
    final = game_frame(line="Hello")
    feed(worker, [game_frame(line="Hel"), final, final, final])
    empty = game_frame(speaker="", line="")
    feed(worker, [empty] * (MISSES_TO_HIDE - 1))
    assert ("dialogue_visible", False) not in log  # one bad frame does not blank the HUD
    feed(worker, [empty])
    assert log[-1] == ("dialogue_visible", False)


def test_reading_without_speaker_never_shows(monkeypatch):
    worker, log = worker_with_readings(monkeypatch, [None, None, None])
    feed(worker, [game_frame(line="a"), game_frame(line="ab"), game_frame(line="abc")])
    assert not [entry for entry in log if entry[0] == "dialogue_text"]


# ----- real OCR (slow: loads the models) -----


@pytest.mark.slow
def test_real_ocr_reads_speaker_and_line():
    pytest.importorskip("paddleocr")
    area = DialogueArea.from_frame(game_frame("Paimon", "Hello traveler, welcome back"))
    assert area.read(0.5) == Dialogue("Paimon", "Hello traveler, welcome back")


def test_next_line_is_read_after_the_previous_one_settled(monkeypatch):
    """A new settled image must OCR again; locking one line must not block the next."""
    first = Dialogue("Paimon", "Hello")
    second = Dialogue("Paimon", "Goodbye")
    worker, log = worker_with_readings(monkeypatch, [first, second])
    a = game_frame(line="Hello")
    b = game_frame(line="Goodbye")
    feed(worker, [a, a, a])  # settle on Hello
    assert ("dialogue_text", "Paimon", "Hello") in log
    assert ("dialogue_ready", "Paimon", "Hello") in log
    feed(worker, [b, b, b])  # settle on Goodbye
    assert ("dialogue_text", "Paimon", "Goodbye") in log
    assert ("dialogue_ready", "Paimon", "Goodbye") in log


def test_a_failed_ocr_is_retried_once_on_settle(monkeypatch):
    """Progressive miss: settle still OCR's once so an empty HUD can recover."""
    worker, log = worker_with_readings(monkeypatch, [None, None])
    frame = game_frame(line="Hello")
    feed(worker, [frame, frame, frame, frame, frame])
    assert worker.stats.ocr_runs == 2
    assert worker.stats.ocr_skipped >= 3
    assert not [entry for entry in log if entry[0] == "dialogue_text"]
    assert worker.reading_locked


def test_ocr_noise_does_not_replace_hud_unless_mostly_different(monkeypatch):
    """Near-identical OCR jitter stays off the HUD; a ≥70% different line replaces it."""
    first = Dialogue("Paimon", "Welcome to Mondstadt")
    noisy = Dialogue("Paimon", "Welcome to Mondstad")  # small OCR jitter
    other = Dialogue("Paimon", "The warehouse opens at dawn tomorrow")  # clearly another line
    worker, log = worker_with_readings(monkeypatch, [first, noisy, other])
    feed(worker, [game_frame(line="a"), game_frame(line="ab"), game_frame(line="abc")])
    texts = [entry for entry in log if entry[0] == "dialogue_text"]
    assert texts == [
        ("dialogue_text", "Paimon", "Welcome to Mondstadt"),
        ("dialogue_text", "Paimon", "The warehouse opens at dawn tomorrow"),
    ]


def test_speaker_title_on_the_same_crop_is_stripped(monkeypatch):
    FakeOcr(monkeypatch, ["布兰琪「蒙德百货」售货员", "您好"])
    area = DialogueArea.from_frame(game_frame("布兰琪", "您好"))
    assert area.read(0.9, language="zh-Hans") == Dialogue("布兰琪", "您好")


def frame_with_name_above_title(
    name: str = "Blanche",
    title: str = "Shopkeeper, Mondstadt General Goods",
    line: str = "I'm listening.",
) -> np.ndarray:
    """English layout: short gold name above a wider gold title, white line below."""
    height, width = 870, 1350
    frame = np.zeros((height, width, 3), np.uint8)
    # Name higher and shorter; title lower and much wider (would win a pure area pick).
    cv2.putText(frame, name, (560, 690), cv2.FONT_HERSHEY_SIMPLEX, 1.0, GOLD_BGR, 3)
    cv2.putText(frame, title, (280, 730), cv2.FONT_HERSHEY_SIMPLEX, 0.7, GOLD_BGR, 2)
    cv2.putText(frame, line, (420, 780), cv2.FONT_HERSHEY_SIMPLEX, 1.0, WHITE_BGR, 2)
    return frame


def test_topmost_gold_line_is_the_speaker_not_the_wider_title(monkeypatch):
    """Genshin draws Blanche above 'Shopkeeper, …'; title must not win by area."""
    FakeOcr(monkeypatch, ["Blanche", "I'm listening."])
    area = DialogueArea.from_frame(frame_with_name_above_title())
    gold = find_lines(area.gold, 3)
    assert len(gold) >= 2
    assert gold[0].area < gold[1].area  # title is the bigger blob
    assert area.read(0.9, language="en") == Dialogue(speaker="Blanche", line="I'm listening.")


# ----- the final, thorough read before translation -----


def final_read_worker(monkeypatch, quick, thorough, verify_seconds=0.0):
    """A worker with the final read on. `quick` answers normal reads, `thorough` the final one."""
    quick, thorough = list(quick), list(thorough)
    calls = []

    def read(self, min_score, names=None, language="zh-Hans", thorough_read=False, **kwargs):
        is_thorough = kwargs.get("thorough", thorough_read)
        calls.append(is_thorough)
        return (thorough if is_thorough else quick).pop(0)

    monkeypatch.setattr(DialogueArea, "read", read)
    bridge = FakeBridge()
    worker = DialogueWorker(bridge)
    worker.final_read = True
    worker.verify_seconds = verify_seconds
    return worker, bridge.log, calls


def test_final_read_replaces_a_line_the_quick_reads_cut_short(monkeypatch):
    quick = Dialogue("Sara", "Welcome to Good Hunter.")
    full = Dialogue("Sara", "Welcome to Good Hunter. How can I help you?")
    worker, log, calls = final_read_worker(monkeypatch, [quick], [full])
    frame = game_frame(line="Welcome")
    feed(worker, [frame, frame, frame])
    assert calls == [False, True]  # one quick read, then the final read
    assert ("dialogue_text", "Sara", full.line) in log
    assert ("dialogue_ready", "Sara", full.line) in log
    assert not [entry for entry in log if entry == ("dialogue_ready", "Sara", quick.line)]


def test_final_read_waits_for_the_text_to_stand_still(monkeypatch):
    hello = Dialogue("Paimon", "Hello")
    worker, log, calls = final_read_worker(monkeypatch, [hello], [hello], verify_seconds=3600)
    frame = game_frame(line="Hello")
    feed(worker, [frame] * 6)
    assert calls == [False]  # no final read yet: the wait is not over
    assert not [entry for entry in log if entry[0] == "dialogue_ready"]


def test_a_final_read_that_saw_less_keeps_the_longer_line(monkeypatch):
    long = Dialogue("Paimon", "Hello traveler")
    short = Dialogue("Paimon", "Hello")
    worker, log, _ = final_read_worker(monkeypatch, [long], [short])
    frame = game_frame(line="Hello traveler")
    feed(worker, [frame, frame, frame])
    assert ("dialogue_ready", "Paimon", "Hello traveler") in log
    assert not [entry for entry in log if entry == ("dialogue_ready", "Paimon", "Hello")]


def test_final_read_failure_falls_back_to_the_shown_line(monkeypatch):
    hello = Dialogue("Paimon", "Hello")
    worker, log, _ = final_read_worker(monkeypatch, [hello], [None])
    frame = game_frame(line="Hello")
    feed(worker, [frame, frame, frame])
    assert ("dialogue_ready", "Paimon", "Hello") in log


def test_reading_order_keeps_words_of_one_row_left_to_right():
    from src.capture.dialogue import LineBox, reading_order

    # The right word's top edge is one pixel higher; it must still come second.
    left, right = LineBox(10, 101, 60, 131), LineBox(80, 100, 140, 130)
    lower = LineBox(10, 160, 90, 190)
    assert reading_order([right, lower, left]) == [left, right, lower]


def test_white_hud_shapes_above_the_speaker_are_ignored(monkeypatch):
    """Buttons like 'Auto' / 'Hide' sit above the gold speaker name and must not enter the line."""
    height, width = 870, 1350
    frame = np.zeros((height, width, 3), np.uint8)
    # White HUD button above the speaker name:
    cv2.putText(frame, "AUTO", (220, 668), cv2.FONT_HERSHEY_SIMPLEX, 0.8, WHITE_BGR, 2)
    # Gold speaker and white spoken line underneath:
    cv2.putText(frame, "Sara", (560, 710), cv2.FONT_HERSHEY_SIMPLEX, 1.0, GOLD_BGR, 3)
    cv2.putText(frame, "Welcome back", (420, 765), cv2.FONT_HERSHEY_SIMPLEX, 1.0, WHITE_BGR, 2)
    fake = FakeOcr(monkeypatch, ["Sara", "Welcome back"])
    area = DialogueArea.from_frame(frame)
    assert area.read(0.9, language="en") == Dialogue("Sara", "Welcome back")
    assert fake.images_read == 2  # "AUTO" above the speaker was never sent to OCR
