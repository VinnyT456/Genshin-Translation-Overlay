"""PP-OCR text detection and row grouping for the dialogue strip."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass

import numpy as np


# Boxes must be centered within 35%-65% of the dialogue ROI. This rejects most HUD text
# while keeping the centered speaker and subtitle rows, including long wrapped lines.
CENTER_TOLERANCE = 0.15
BOX_SCORE_THRESHOLD = 0.45
ROW_TOLERANCE_RATIO = 0.55
DETECTOR_MODEL = "PP-OCRv6_medium_det"


@dataclass(frozen=True)
class TextBox:
    polygon: np.ndarray
    score: float
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def width(self) -> int:
        return max(1, self.x2 - self.x1)

    @property
    def height(self) -> int:
        return max(1, self.y2 - self.y1)

    @property
    def center_x(self) -> float:
        return (self.x1 + self.x2) / 2

    @property
    def center_y(self) -> float:
        return (self.y1 + self.y2) / 2


@dataclass(frozen=True)
class TextRow:
    """One visual text row, possibly made from multiple detector boxes."""

    boxes: tuple[TextBox, ...]

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        return (
            min(box.x1 for box in self.boxes),
            min(box.y1 for box in self.boxes),
            max(box.x2 for box in self.boxes),
            max(box.y2 for box in self.boxes),
        )


_engine = None
_engine_lock = threading.Lock()
_predict_lock = threading.Lock()


def load() -> None:
    """Load the medium text detector once, outside the capture worker when possible."""
    global _engine
    if _engine is not None:
        return
    with _engine_lock:
        if _engine is not None:
            return
        from paddleocr import TextDetection

        _engine = TextDetection(
            model_name=DETECTOR_MODEL,
            engine="onnxruntime",
            device="cpu",
        )


def _payload(result) -> dict:
    payload = getattr(result, "json", None)
    if callable(payload):
        payload = payload()
    if payload is None:
        payload = result
    if isinstance(payload, str):
        payload = json.loads(payload)
    if hasattr(payload, "to_dict"):
        payload = payload.to_dict()
    if not isinstance(payload, dict):
        raise TypeError(f"Unexpected text detector result type: {type(payload).__name__}")
    while isinstance(payload.get("res"), dict):
        payload = payload["res"]
    return payload


def detect_boxes(
    image: np.ndarray,
    *,
    score_threshold: float = BOX_SCORE_THRESHOLD,
    center_tolerance: float = CENTER_TOLERANCE,
) -> list[TextBox]:
    """Detect text, discarding any proposal whose center is too far from the ROI center."""
    load()
    with _predict_lock:
        results = _engine.predict(image, batch_size=1, box_thresh=score_threshold)
    if not results:
        return []

    payload = _payload(results[0])
    polygons = payload.get("dt_polys")
    if polygons is None:
        polygons = payload.get("dt_boxes", payload.get("boxes", []))
    if polygons is None:
        polygons = []
    scores = payload.get("dt_scores", payload.get("scores", []))
    score_values = np.asarray(scores).reshape(-1) if scores is not None else np.asarray([])
    height, width = image.shape[:2]
    center_x = width / 2
    center_candidates: list[TextBox] = []

    for index, polygon in enumerate(polygons):
        points = np.asarray(polygon, dtype=np.float32).reshape(-1, 2)
        if not len(points) or not np.isfinite(points).all():
            continue
        score = float(score_values[index]) if index < len(score_values) else 1.0
        if score < score_threshold:
            continue

        x1 = max(0, min(width - 1, int(np.floor(points[:, 0].min()))))
        y1 = max(0, min(height - 1, int(np.floor(points[:, 1].min()))))
        x2 = max(x1 + 1, min(width, int(np.ceil(points[:, 0].max()))))
        y2 = max(y1 + 1, min(height, int(np.ceil(points[:, 1].max()))))
        box = TextBox(points, score, x1, y1, x2, y2)

        # Apply a hard gate around the known dialogue center to ignore off-center HUD boxes.
        if abs(box.center_x - center_x) <= width * center_tolerance:
            center_candidates.append(box)

    return center_candidates


def group_rows(boxes: list[TextBox], tolerance_ratio: float = ROW_TOLERANCE_RATIO) -> list[TextRow]:
    """Merge detector boxes on the same baseline, then return rows from top to bottom."""
    if not boxes:
        return []

    typical_height = float(np.median([box.height for box in boxes]))
    tolerance = max(3.0, typical_height * tolerance_ratio)
    groups: list[list[TextBox]] = []

    for box in sorted(boxes, key=lambda item: (item.center_y, item.x1)):
        candidates: list[tuple[float, list[TextBox]]] = []
        for group in groups:
            row_center = float(np.median([item.center_y for item in group]))
            row_height = float(np.median([item.height for item in group]))
            vertical_overlap = max(
                0,
                min(box.y2, max(item.y2 for item in group))
                - max(box.y1, min(item.y1 for item in group)),
            )
            minimum_height = min(box.height, row_height)
            same_band = vertical_overlap >= 0.30 * minimum_height
            close_centers = abs(box.center_y - row_center) <= max(
                tolerance, 0.45 * max(box.height, row_height)
            )
            if same_band or close_centers:
                candidates.append((abs(box.center_y - row_center), group))
        if candidates:
            min(candidates, key=lambda item: item[0])[1].append(box)
        else:
            groups.append([box])

    rows = [TextRow(tuple(sorted(group, key=lambda item: item.x1))) for group in groups]
    return sorted(rows, key=lambda row: (row.bounds[1], row.bounds[0]))


def detect_rows(
    image: np.ndarray,
    *,
    score_threshold: float = BOX_SCORE_THRESHOLD,
    center_tolerance: float = CENTER_TOLERANCE,
    row_tolerance: float = ROW_TOLERANCE_RATIO,
) -> list[TextRow]:
    """Convenience entry point used by the live dialogue reader."""
    return group_rows(
        detect_boxes(image, score_threshold=score_threshold, center_tolerance=center_tolerance),
        tolerance_ratio=row_tolerance,
    )
