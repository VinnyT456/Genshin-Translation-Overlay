"""Read the speaker name and the spoken line from one game frame.

Genshin draws NPC dialogue at the bottom centre of the screen:
    - the speaker's name in gold
    - the line itself in white, underneath

There is no separate "is a dialogue box open?" check. White subtitle rows are the main signal.
Row extraction and HUD updates can proceed even when the gold speaker name is unreadable.

How a frame is read (cheapest checks first, so most frames never reach OCR):
    1. cut out the dialogue area and build a gold mask and a white mask
    2. enough white subtitle pixels?             (`could_hold_dialogue`)
    3. detect text boxes, keep only boxes near the dialogue area's horizontal center,
       and group them into rows
    4. use HSV gold pixels to identify up to two leading speaker/title rows; read all
       remaining rows as subtitle text (`DialogueArea.read`)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from src.capture import ocr
from src.capture import text_detector
from src.capture.languages import DEFAULT_LANGUAGE
from src.log import log
from src.services.ocr_dialogue import parse_speaker

# The part of the frame that holds the name and the line, as fractions of the frame size.
# The left and right edges are cut off because they only hold unrelated HUD elements.
# Start high enough to include the NPC's name as well as the title and spoken subtitle. At 0.75
# the capture started below names such as "Timaeus", so OCR misidentified the gold job title.
AREA_TOP, AREA_BOTTOM = 0.70, 0.98
AREA_LEFT, AREA_RIGHT = 0.15, 0.85

# Every frame is scaled to this height before anything else. That keeps pixel counts, and
# therefore OCR time, the same whether the game runs windowed, fullscreen, or on Retina.
WORK_HEIGHT = 870

# HSV colour ranges (OpenCV: hue 0..179, saturation and value 0..255).
WHITE_RANGE = (np.array([0, 0, 200]), np.array([179, 60, 255]))  # bright, almost no colour
GOLD_RANGE = (np.array([15, 100, 150]), np.array([35, 255, 255]))  # yellow-orange, saturated

# With fewer text-coloured pixels than this there cannot be a name or a line, so OCR is
# skipped. This keeps the CPU quiet while you are exploring instead of talking to someone.
MIN_TEXT_PIXELS = 60

# Size of the thumbnail used to notice whether the text changed between two frames. Large
# enough that a single new character changes a few of its pixels clearly.
THUMBNAIL_SIZE = (320, 48)
# Two thumbnails show different text when at least this many pixels differ by more than
# PIXEL_CHANGE (0..255). Comparing an average instead would miss one added character.
PIXEL_CHANGE = 48
MIN_CHANGED_PIXELS = 3

# Finding text lines: characters of one line are smeared together with a wide, short
# rectangle so the whole line becomes a single blob. 36 px is wider than the gap between
# words but narrower than the gap between the name and unrelated gold scenery.
LINE_SMEAR = (36, 5)
# Blobs outside this height range (in work-size pixels) are specks or scenery, not text.
MIN_LINE_HEIGHT, MAX_LINE_HEIGHT = 12, 70
MIN_LINE_WIDTH = 10
# Empty margin added around a line before OCR; the model reads characters at the very
# edge of a crop badly.
LINE_PADDING = 6
# Keep one selected speaker in the HUD, while trying several centered candidates so one
# contaminated gold blob cannot decide the name by itself.
MAX_SPEAKER_LINES = 1
# Number of upper-center gold candidates to compare with OCR confidence.
SPEAKER_LINE_CANDIDATES = 3
# The gold speaker name may have one gold title row beneath it.
MAX_SPEAKER_MASK_ROWS = 2
MAX_SPOKEN_LINES = 6
MAX_SPOKEN_LINES_FINAL = 8
SPOKEN_SCORE_DROP = 0.08  # e.g. accepts 0.87 rows when the configured score is 0.95
SPOKEN_SCORE_FLOOR = 0.85  # never accept very low-confidence background/UI noise
# The speaker name and subtitle block stay near the horizontal center of this UI strip,
# regardless of where the game camera points. Use normalized ROI coordinates as a prior.
SPEAKER_CENTER_TOLERANCE = 0.15  # candidate center must land within 35%-65% of the ROI width
SPEAKER_MAX_WIDTH_RATIO = 0.45
SPEAKER_SEARCH_X = (0.30, 0.70)
SPEAKER_FALLBACK_Y = (0.05, 0.40)
SPEAKER_TEXT_GAP = (0.12, 0.38)
SPEAKER_EXPECTED_GAP = 0.22
SPOKEN_CENTER_TOLERANCE = 0.24
SPOKEN_MAX_BOTTOM_RATIO = 0.86
# "Lv.50" and similar are gold in the game's HUD but are not names.
LEVEL_LABEL = re.compile(r"^\s*lv\.?\s*\d+\s*$", re.IGNORECASE)

# Speaker names are remembered by a small picture of the name. A picture counts as the same
# name when fewer than this many of its pixels differ clearly.
NAME_PICTURE_SIZE = (128, 24)
NAME_MAX_CHANGED_PIXELS = 12
# How many different recent names are remembered (a conversation rarely has more than a few).
NAMES_REMEMBERED = 4


def strip_region(x: float, y: float, width: float, height: float) -> tuple[float, float, float, float]:
    """Where the dialogue strip sits inside a window at (x, y) of the given size.

    Used to ask macOS for just that part of the window instead of the whole thing, which is
    several times less data to copy and convert for every frame.
    """
    return (
        x + width * AREA_LEFT,
        y + height * AREA_TOP,
        width * (AREA_RIGHT - AREA_LEFT),
        height * (AREA_BOTTOM - AREA_TOP),
    )


def cut_strip(frame: np.ndarray) -> np.ndarray:
    """Cut the dialogue strip out of a full-window BGR frame (same part as `strip_region`)."""
    height, width = frame.shape[:2]
    return frame[
        int(height * AREA_TOP) : int(height * AREA_BOTTOM),
        int(width * AREA_LEFT) : int(width * AREA_RIGHT),
    ]


@dataclass(frozen=True)
class Dialogue:
    """One detected subtitle; `speaker` can be empty when name OCR misses."""

    speaker: str  # raw OCR text, may still include a title such as 「蒙德百货」售货员
    line: str


@dataclass(frozen=True)
class LineBox:
    """Where one line of text sits in the dialogue area, in pixels."""

    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def area(self) -> int:
        return (self.x2 - self.x1) * (self.y2 - self.y1)


def find_lines(mask: np.ndarray, limit: int, *, min_y: int = 0) -> list[LineBox]:
    """Find the lines of text in a colour mask, in reading order (top to bottom, left to right).

    Nearby contours on the same baseline are combined first, so a line with several separated
    word groups still counts as one line. Then return at most `limit` lines, preferring the
    largest rows over specks. When `min_y` is given, shapes above it are ignored first.
    """
    # Smear each line into one solid blob, then take the outline of every blob.
    smeared = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, LINE_SMEAR))
    outlines, _ = cv2.findContours(smeared, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    lines: list[LineBox] = []
    for outline in outlines:
        x, y, width, height = cv2.boundingRect(outline)
        if y + height // 2 < min_y:
            continue
        looks_like_text = MIN_LINE_HEIGHT <= height <= MAX_LINE_HEIGHT and width >= MIN_LINE_WIDTH
        if looks_like_text:
            lines.append(LineBox(x, y, x + width, y + height))

    # Rank whole rows, not their individual contours. A wrapped subtitle can have several
    # disconnected word groups on each row; limiting contours first can keep only fragments
    # from the bottom row and discard the earlier rows entirely.
    rows = merge_line_fragments(lines)
    biggest = sorted(rows, key=lambda line: line.area, reverse=True)[:limit]
    return reading_order(biggest)


def find_speaker_lines(
    mask: np.ndarray,
    text_top: int | None = None,
    limit: int = SPEAKER_LINE_CANDIDATES,
) -> list[LineBox]:
    """Find several plausible gold name rows so OCR confidence can choose the best one."""
    height, width = mask.shape[:2]
    # Search above the first subtitle row so names track the dialogue block when it shifts
    # vertically for different line counts. Fall back to a broad upper band if text is absent.
    x1, x2 = int(width * SPEAKER_SEARCH_X[0]), int(width * SPEAKER_SEARCH_X[1])
    if text_top is None:
        y1 = int(height * SPEAKER_FALLBACK_Y[0])
        y2 = int(height * SPEAKER_FALLBACK_Y[1])
        expected_y = height * 0.22
    else:
        min_center = text_top - height * SPEAKER_TEXT_GAP[1]
        max_center = text_top - height * SPEAKER_TEXT_GAP[0]
        padding = MAX_LINE_HEIGHT // 2
        y1 = max(0, int(min_center - padding))
        y2 = min(height, int(max_center + padding))
        expected_y = text_top - height * SPEAKER_EXPECTED_GAP
    y1 = max(0, y1)
    y2 = min(height, y2)
    if x2 <= x1 or y2 <= y1:
        return []
    candidates = find_lines(
        mask[y1:y2, x1:x2], max(SPEAKER_LINE_CANDIDATES + 12, 16)
    )
    candidates = [
        LineBox(box.x1 + x1, box.y1 + y1, box.x2 + x1, box.y2 + y1)
        for box in candidates
    ]
    plausible = [
        box
        for box in candidates
        if (box.x2 - box.x1) <= width * SPEAKER_MAX_WIDTH_RATIO
        and abs((box.x1 + box.x2) / 2 - width / 2) <= width * SPEAKER_CENTER_TOLERANCE
        and (
            text_top is None
            or SPEAKER_TEXT_GAP[0]
            <= (text_top - (box.y1 + box.y2) / 2) / height
            <= SPEAKER_TEXT_GAP[1]
        )
    ]
    if not plausible:
        return []
    # Prefer the name's expected upper position, then center alignment and substantial text.
    plausible.sort(
        key=lambda box: (
            abs((box.y1 + box.y2) / 2 - expected_y),
            abs((box.x1 + box.x2) / 2 - width / 2),
            -box.area,
        )
    )
    # Nearby boxes from one word line are duplicates, not separate name hypotheses.
    unique: list[LineBox] = []
    for box in plausible:
        center_y = (box.y1 + box.y2) / 2
        if any(
            abs(center_y - (other.y1 + other.y2) / 2)
            <= 0.5 * min(box.y2 - box.y1, other.y2 - other.y1)
            for other in unique
        ):
            continue
        unique.append(box)
        if len(unique) >= limit:
            break
    return unique


def find_speaker_line(mask: np.ndarray, text_top: int | None = None) -> LineBox | None:
    """Return the most likely speaker box for tools that need a single geometric guess."""
    candidates = find_speaker_lines(mask, text_top=text_top, limit=1)
    return candidates[0] if candidates else None


def cluster_spoken_rows(
    rows: list[LineBox],
    width: int,
    height: int,
    speaker_center: float | None = None,
) -> list[LineBox]:
    """Keep subtitle rows in the centered cluster aligned with the speaker/UI anchor."""
    roi_center = width / 2
    anchor = roi_center if speaker_center is None else speaker_center
    eligible = [
        row
        for row in rows
        if row.y2 <= height * SPOKEN_MAX_BOTTOM_RATIO
        and abs((row.x1 + row.x2) / 2 - roi_center) <= width * SPOKEN_CENTER_TOLERANCE
        and abs((row.x1 + row.x2) / 2 - anchor) <= width * SPOKEN_CENTER_TOLERANCE
    ]
    # Group line boxes by horizontal center. A stray bright patch at the far side of the ROI
    # should not join the subtitle block just because it happens to share a vertical band.
    clusters: list[list[LineBox]] = []
    for row in sorted(eligible, key=lambda box: (box.x1 + box.x2) / 2):
        center = (row.x1 + row.x2) / 2
        for cluster in clusters:
            cluster_center = sum((box.x1 + box.x2) / 2 for box in cluster) / len(cluster)
            if abs(center - cluster_center) <= width * 0.10:
                cluster.append(row)
                break
        else:
            clusters.append([row])
    if not clusters:
        return []
    best = min(
        clusters,
        key=lambda cluster: (
            abs(sum((box.x1 + box.x2) / 2 for box in cluster) / len(cluster) - anchor),
            -len(cluster),
            -sum(box.area for box in cluster),
        ),
    )
    return sorted(best, key=lambda box: (box.y1, box.x1))


def find_dialogue_rows(mask: np.ndarray, limit: int, *, min_y: int = 0) -> list[LineBox]:
    """Combine horizontal ink bands and contour rows so one detector can recover the other.

    The HSV mask gives us clean text pixels. Horizontal projection is good at finding short
    lower rows that lose the area contest; contours are good at splitting rows when the mask
    has gaps. Matching rows are merged, then returned in reading order.
    """
    region_top = max(0, min_y)
    region = mask[region_top:, :]
    if region.size == 0:
        return []

    row_ink = np.count_nonzero(region, axis=1)
    peak = int(row_ink.max(initial=0))
    projection_rows: list[LineBox] = []
    if peak:
        active = (row_ink >= max(3, int(peak * 0.07))).astype(np.uint8)
        # Bridge tiny gaps caused by anti-aliased or thin strokes, without joining text lines.
        active = cv2.morphologyEx(
            active.reshape(-1, 1),
            cv2.MORPH_CLOSE,
            np.ones((3, 1), np.uint8),
        ).ravel()
        changes = np.diff(np.pad(active.astype(np.int8), (1, 1)))
        starts = np.flatnonzero(changes == 1)
        ends = np.flatnonzero(changes == -1)
        for start, end in zip(starts, ends):
            line = region[start:end, :]
            line_height = end - start
            if not MIN_LINE_HEIGHT <= line_height <= MAX_LINE_HEIGHT:
                continue
            column_ink = np.count_nonzero(line, axis=0)
            column_peak = int(column_ink.max(initial=0))
            if not column_peak:
                continue
            active_columns = np.flatnonzero(column_ink >= max(2, int(column_peak * 0.05)))
            if not len(active_columns):
                continue
            x1, x2 = int(active_columns[0]), int(active_columns[-1]) + 1
            if x2 - x1 < MIN_LINE_WIDTH or np.count_nonzero(line[:, x1:x2]) < MIN_TEXT_PIXELS // 2:
                continue
            projection_rows.append(
                LineBox(x1, region_top + int(start), x2, region_top + int(end))
            )

    # Keep contour detection as a second opinion. Projection rows define the vertical bands;
    # contours may widen a matching row, but must not expand its height into another row.
    contour_rows = find_lines(mask, max(limit + 4, 10), min_y=region_top)
    rows = list(projection_rows)
    for contour in contour_rows:
        center = (contour.y1 + contour.y2) / 2
        contour_height = contour.y2 - contour.y1
        matches: list[int] = []
        overlaps_projection = False
        for index, row in enumerate(projection_rows):
            row_height = row.y2 - row.y1
            overlap = max(0, min(row.y2, contour.y2) - max(row.y1, contour.y1))
            min_height = min(row_height, contour_height)
            overlaps_projection |= overlap > 0
            same_baseline = abs(center - (row.y1 + row.y2) / 2) <= max(4, 0.30 * min_height)
            enough_vertical_overlap = overlap >= 0.25 * min_height
            if same_baseline and enough_vertical_overlap:
                matches.append(index)

        if len(matches) == 1:
            index = matches[0]
            row = rows[index]
            # Preserve the projection's row height. A contour can extend across two lines.
            rows[index] = LineBox(min(row.x1, contour.x1), row.y1, max(row.x2, contour.x2), row.y2)
        elif not matches and not overlaps_projection:
            # Keep a contour-only row when projection missed it entirely. If it overlaps a
            # projection band but does not match its baseline, it is likely a merged duplicate.
            rows.append(contour)

    if len(rows) > limit:
        rows = sorted(rows, key=lambda line: line.area, reverse=True)[:limit]
    return reading_order(rows)


def merge_line_fragments(lines: list[LineBox]) -> list[LineBox]:
    """Combine horizontally separated contours that share a text baseline."""
    rows: list[list[LineBox]] = []
    for line in sorted(lines, key=lambda box: ((box.y1 + box.y2) / 2, box.x1)):
        center = (line.y1 + line.y2) / 2
        for row in rows:
            row_center = sum((box.y1 + box.y2) / 2 for box in row) / len(row)
            row_height = max(box.y2 - box.y1 for box in row)
            line_height = line.y2 - line.y1
            if abs(center - row_center) <= 0.6 * max(row_height, line_height):
                row.append(line)
                break
        else:
            rows.append([line])

    return [
        LineBox(
            min(box.x1 for box in row),
            min(box.y1 for box in row),
            max(box.x2 for box in row),
            max(box.y2 for box in row),
        )
        for row in rows
    ]


def reading_order(lines: list[LineBox]) -> list[LineBox]:
    """Top to bottom by row, left to right inside a row.

    Blobs whose tops differ by a pixel or two belong to the same row; sorting by the raw top
    edge would put a word before its left neighbour and scramble the line.
    """
    rows: list[list[LineBox]] = []
    for line in sorted(lines, key=lambda box: (box.y1, box.x1)):
        for row in rows:
            first = row[0]
            if abs(line.y1 - first.y1) <= 0.6 * (first.y2 - first.y1):
                row.append(line)
                break
        else:
            rows.append([line])
    return [line for row in rows for line in sorted(row, key=lambda box: box.x1)]


def crop_line(mask: np.ndarray, line: LineBox) -> np.ndarray:
    """Cut one line out of a mask, with a little empty margin around it."""
    height, width = mask.shape[:2]
    top, bottom = max(0, line.y1 - LINE_PADDING), min(height, line.y2 + LINE_PADDING)
    left, right = max(0, line.x1 - LINE_PADDING), min(width, line.x2 + LINE_PADDING)
    return mask[top:bottom, left:right]


def crop_color(image: np.ndarray, line: LineBox) -> np.ndarray:
    """Cut one detector row from the original color image with a small recognition margin."""
    height, width = image.shape[:2]
    top, bottom = max(0, line.y1 - LINE_PADDING), min(height, line.y2 + LINE_PADDING)
    left, right = max(0, line.x1 - LINE_PADDING), min(width, line.x2 + LINE_PADDING)
    return image[top:bottom, left:right]


def is_speaker_name(text: str) -> bool:
    """A speaker name needs at least one letter or Chinese character.

    This rejects readings made only of digits and punctuation ("50", "1,200", "12/30") and
    level labels ("Lv.50"). Those are gold in the game's HUD but are never a speaker.
    """
    if LEVEL_LABEL.match(text):
        return False
    return any(character.isalpha() for character in text)


class NameMemory:
    """Remembers recently read speaker names, so a name is not read again every frame.

    While someone talks, their name stays the same on every frame; only the line changes.
    Recognising the name again is wasted work, so a name is looked up by its picture first.
    """

    def __init__(self) -> None:
        # Newest last: (small picture of the name, what OCR read for it).
        self.entries: list[tuple[np.ndarray, ocr.Recognised]] = []

    @staticmethod
    def picture(crop: np.ndarray) -> np.ndarray:
        return cv2.resize(crop, NAME_PICTURE_SIZE, interpolation=cv2.INTER_AREA)

    def recall(self, crop: np.ndarray) -> ocr.Recognised | None:
        """The earlier reading for a name that looks the same as `crop`, if there is one."""
        picture = self.picture(crop)
        for remembered, reading in self.entries:
            difference = cv2.absdiff(remembered, picture)
            changed = cv2.countNonZero(cv2.threshold(difference, PIXEL_CHANGE, 255, cv2.THRESH_BINARY)[1])
            if changed < NAME_MAX_CHANGED_PIXELS:
                return reading
        return None

    def remember(self, crop: np.ndarray, reading: ocr.Recognised) -> None:
        self.entries.append((self.picture(crop), reading))
        del self.entries[:-NAMES_REMEMBERED]  # forget the oldest beyond the limit


@dataclass(frozen=True)
class DialogueArea:
    """The dialogue part of a frame, with source pixels and gold/white HSV masks.

    Each mask is a black image where pixels of that text colour are white (255).
    """

    gold: np.ndarray
    white: np.ndarray
    bgr: np.ndarray

    @classmethod
    def from_frame(cls, frame: np.ndarray) -> DialogueArea:
        """Cut the dialogue strip out of a full BGR frame and build both colour masks."""
        return cls.from_strip(cut_strip(frame))

    @classmethod
    def from_strip(cls, strip: np.ndarray) -> DialogueArea:
        """Build both colour masks from the dialogue strip (see `cut_strip`)."""
        # Normalise the size (see WORK_HEIGHT). The strip is a fixed fraction of the window,
        # so the window's height is the strip's height divided by that fraction.
        window_height = strip.shape[0] / (AREA_BOTTOM - AREA_TOP)
        scale = WORK_HEIGHT / window_height
        # Tiny differences are not worth a resize.
        if abs(scale - 1) > 0.02:
            strip = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

        # Colour ranges are much easier to express in HSV than in BGR.
        hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
        return cls(
            gold=cv2.inRange(hsv, *GOLD_RANGE),
            white=cv2.inRange(hsv, *WHITE_RANGE),
            bgr=strip,
        )

    def could_hold_dialogue(self) -> bool:
        """Cheap pre-check: subtitle text can be read even when the gold name is missed."""
        return cv2.countNonZero(self.white) >= MIN_TEXT_PIXELS

    def thumbnail(self) -> np.ndarray:
        """A tiny view of the white subtitle rows for text-change detection.

        Watch the full lower subtitle area so a new wrapped row at the bottom wakes OCR. The
        continue marker is gold, so it is naturally excluded from this white-text mask.
        """
        return cv2.resize(self.white, THUMBNAIL_SIZE, interpolation=cv2.INTER_AREA)

    def read(
        self,
        min_score: float,
        names: NameMemory | None = None,
        language: str = DEFAULT_LANGUAGE,
        thorough: bool = False,
    ) -> Dialogue | None:
        """Detect centered text rows, use gold HSV pixels for the speaker, and read the line.

        PP-OCR proposes the text boxes. Boxes whose centers are outside the central 35%-65%
        of the dialogue ROI are discarded before rows are grouped. The first one or two gold
        rows are the speaker and optional title; rows below them are subtitle text. Pass a
        `NameMemory` to skip reading a name that was already read on an earlier frame.
        `language` selects the recognizer (see `capture.languages`).
        Returns a line with an empty speaker when the name is unreadable. A line is omitted only
        when no spoken rows survive OCR.

        `thorough` is the optional final full-text read. Both modes allow spoken rows a small
        confidence margin; the speaker name still uses the configured threshold.
        """
        # Allow spoken rows a little below the configured threshold (0.87 at the default 0.95).
        # Keep the stricter configured threshold for speaker names.
        spoken_floor = min(
            max(SPOKEN_SCORE_FLOOR, min_score - SPOKEN_SCORE_DROP), min_score
        )

        # Text detection determines where rows are. HSV is only used to identify the leading
        # gold speaker and optional title; it no longer decides where subtitle rows begin/end.
        detected_rows = text_detector.detect_rows(self.bgr)
        if not detected_rows:
            return None

        rows = [LineBox(*row.bounds) for row in detected_rows]

        def gold_ink(box: LineBox) -> int:
            patch = self.gold[box.y1:box.y2, box.x1:box.x2]
            return cv2.countNonZero(patch) if patch.size else 0

        # In Genshin, the top one or two gold rows are the speaker and (sometimes) their
        # subtitle/title. If the speaker mask is absent, no rows are reserved for a speaker.
        # The first non-gold row starts the spoken text, even if it is short.
        leading_gold_rows: list[LineBox] = []
        for box in rows[:MAX_SPEAKER_MASK_ROWS]:
            minimum_gold_ink = max(8, int(box.area * 0.003))
            if gold_ink(box) < minimum_gold_ink:
                break
            leading_gold_rows.append(box)

        speaker_box = leading_gold_rows[0] if leading_gold_rows else None
        speaker = ""
        if speaker_box is not None:
            speaker_crop = crop_line(self.gold, speaker_box)
            reading = names.recall(speaker_crop) if names else None
            if reading is None:
                reading = ocr.recognise([speaker_crop], language)[0]
            if reading.score >= min_score and is_speaker_name(reading.text):
                speaker = parse_speaker(reading.text, language).name_original
                if names:
                    names.remember(speaker_crop, reading)

        # Anything after the leading gold speaker/title rows is dialogue text. The detector's
        # per-box center filter and row grouping have already rejected off-center HUD clutter.
        row_limit = MAX_SPOKEN_LINES_FINAL if thorough else MAX_SPOKEN_LINES
        spoken_boxes = rows[len(leading_gold_rows):][:row_limit]
        if not spoken_boxes:
            return None
        spoken_readings = ocr.recognise(
            [crop_color(self.bgr, box) for box in spoken_boxes], language
        )

        if thorough:
            rows = " | ".join(
                f"y={box.y1}:{reading.text!r} ({reading.score:.2f}, "
                f"{'kept' if reading.score >= spoken_floor and reading.text.strip() else 'dropped'})"
                for box, reading in zip(spoken_boxes, spoken_readings)
            )
            log(
                "ocr-detail",
                f"final subtitle rows={len(spoken_boxes)}/{len(spoken_readings)} "
                f"via centered text detector threshold={spoken_floor:.2f}: {rows or '(none)'}",
            )

        accepted_rows = [
            reading
            for reading in spoken_readings
            if reading.score >= spoken_floor and reading.text.strip()
        ]
        if thorough and len(accepted_rows) < len(spoken_readings):
            log(
                "ocr-detail",
                f"final read incomplete: recognized {len(accepted_rows)} of "
                f"{len(spoken_readings)} detected rows",
            )
            return None

        spoken_parts = [r.text for r in accepted_rows]

        if not spoken_parts:
            return None
        # Strip any title glued onto the same crop (e.g. 布兰琪「蒙德百货」售货员 → 布兰琪).
        # Keep the text result available even when the speaker could not be read.
        return Dialogue(speaker=speaker, line=" ".join(spoken_parts).strip())


def same_text(previous: np.ndarray | None, current: np.ndarray) -> bool:
    """True when two thumbnails (see `DialogueArea.thumbnail`) show the same text."""
    if previous is None or previous.shape != current.shape:
        return False
    difference = cv2.absdiff(previous, current)
    changed_pixels = cv2.countNonZero(cv2.threshold(difference, PIXEL_CHANGE, 255, cv2.THRESH_BINARY)[1])
    return changed_pixels < MIN_CHANGED_PIXELS
