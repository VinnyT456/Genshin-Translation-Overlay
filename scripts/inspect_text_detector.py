#!/usr/bin/env python3
"""Inspect PP-OCRv6 text detections and grouped dialogue rows on live Genshin frames.

Run from the project root while Genshin is open:
    uv run python scripts/inspect_text_detector.py

This displays the live ROI with detector boxes and rows. Boxes outside the horizontal center
tolerance are ignored; HSV marks the first one or two gold rows as speaker/title, and rows
after them as dialogue text. Press R to run the existing recognizer on grouped row crops,
Space to freeze/unfreeze the game frame, S to save the current views, and Q/Esc to quit.
Sliders adjust the crop, detector score, row tolerance, and center tolerance.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np

from src.capture.dialogue import (
    AREA_BOTTOM,
    AREA_LEFT,
    AREA_RIGHT,
    AREA_TOP,
    GOLD_RANGE,
    MAX_SPEAKER_MASK_ROWS,
    WHITE_RANGE,
)
from src.capture.languages import BY_CODE
from src.macos.game_window import find_game_window, snapshot
from src.macos.genshin_app import get_genshin_pid


@dataclass(frozen=True)
class DetectedBox:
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
    def center_y(self) -> float:
        return (self.y1 + self.y2) / 2


@dataclass(frozen=True)
class RowGroup:
    boxes: tuple[DetectedBox, ...]

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        return (
            min(box.x1 for box in self.boxes),
            min(box.y1 for box in self.boxes),
            max(box.x2 for box in self.boxes),
            max(box.y2 for box in self.boxes),
        )

    @property
    def score(self) -> float:
        return sum(box.score for box in self.boxes) / len(self.boxes)


def trackbar_noop(_value: int) -> None:
    pass


def create_controls(window_name: str) -> None:
    """Attach all adjustment sliders to the single ROI preview window."""
    # ROI sliders use tenths of a percent (about one capture pixel per step on a 1k-wide
    # window); detector and grouping sliders use thousandths for finer tuning.
    cv2.createTrackbar("ROI left x0.1%", window_name, round(AREA_LEFT * 1000), 800, trackbar_noop)
    cv2.createTrackbar("ROI right x0.1%", window_name, round(AREA_RIGHT * 1000), 1000, trackbar_noop)
    cv2.createTrackbar("ROI top x0.1%", window_name, round(AREA_TOP * 1000), 950, trackbar_noop)
    cv2.createTrackbar("ROI bottom x0.1%", window_name, round(AREA_BOTTOM * 1000), 1000, trackbar_noop)
    cv2.createTrackbar("Box score x0.001", window_name, 450, 950, trackbar_noop)
    cv2.createTrackbar("Row tolerance x0.001", window_name, 550, 1500, trackbar_noop)
    cv2.createTrackbar("Center tolerance x0.001", window_name, 150, 400, trackbar_noop)


def current_settings(frame: np.ndarray, window_name: str) -> dict[str, float | int]:
    left = cv2.getTrackbarPos("ROI left x0.1%", window_name)
    right = cv2.getTrackbarPos("ROI right x0.1%", window_name)
    top = cv2.getTrackbarPos("ROI top x0.1%", window_name)
    bottom = cv2.getTrackbarPos("ROI bottom x0.1%", window_name)

    # Keep the crop valid while the user moves the sliders past one another.
    left = min(left, 940)
    right = max(right, left + 50)
    right = min(right, 1000)
    top = min(top, 940)
    bottom = max(bottom, top + 50)
    bottom = min(bottom, 1000)

    return {
        "left": left / 1000,
        "right": right / 1000,
        "top": top / 1000,
        "bottom": bottom / 1000,
        "box_score": max(0.05, cv2.getTrackbarPos("Box score x0.001", window_name) / 1000),
        "row_tolerance": max(0.05, cv2.getTrackbarPos("Row tolerance x0.001", window_name) / 1000),
        "center_tolerance": max(0.05, cv2.getTrackbarPos("Center tolerance x0.001", window_name) / 1000),
        "width": frame.shape[1],
        "height": frame.shape[0],
    }


def crop_roi(frame: np.ndarray, settings: dict[str, float | int]) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    height, width = frame.shape[:2]
    x1 = int(width * float(settings["left"]))
    x2 = int(width * float(settings["right"]))
    y1 = int(height * float(settings["top"]))
    y2 = int(height * float(settings["bottom"]))
    return frame[y1:y2, x1:x2].copy(), (x1, y1, x2, y2)


def result_payload(result) -> dict:
    """Unwrap PaddleOCR's result object across its dict/JSON result representations."""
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

    while isinstance(payload, dict) and isinstance(payload.get("res"), dict):
        payload = payload["res"]
    return payload


def detect_boxes(
    detector,
    roi: np.ndarray,
    score_threshold: float,
    center_tolerance: float,
) -> list[DetectedBox]:
    results = detector.predict(roi, batch_size=1, box_thresh=score_threshold)
    if not results:
        return []
    payload = result_payload(results[0])
    polygons = payload.get("dt_polys")
    if polygons is None:
        polygons = payload.get("dt_boxes", payload.get("boxes", []))
    scores = payload.get("dt_scores", payload.get("scores", []))

    center_candidates: list[DetectedBox] = []
    for index, polygon in enumerate(polygons):
        points = np.asarray(polygon, dtype=np.float32).reshape(-1, 2)
        if not len(points):
            continue
        score = float(scores[index]) if index < len(scores) else 1.0
        if score < score_threshold:
            continue
        height, width = roi.shape[:2]
        x1 = max(0, min(width - 1, int(np.floor(points[:, 0].min()))))
        y1 = max(0, min(height - 1, int(np.floor(points[:, 1].min()))))
        x2 = max(x1 + 1, min(width, int(np.ceil(points[:, 0].max()))))
        y2 = max(y1 + 1, min(height, int(np.ceil(points[:, 1].max()))))
        if abs((x1 + x2) / 2 - width / 2) > width * center_tolerance:
            continue
        center_candidates.append(DetectedBox(points, score, x1, y1, x2, y2))

    return center_candidates


def group_into_rows(boxes: list[DetectedBox], tolerance_ratio: float) -> list[RowGroup]:
    """Group boxes sharing a text baseline, without using color to drop detections."""
    if not boxes:
        return []
    typical_height = float(np.median([box.height for box in boxes]))
    tolerance = max(3.0, typical_height * tolerance_ratio)
    rows: list[list[DetectedBox]] = []

    for box in sorted(boxes, key=lambda item: (item.center_y, item.x1)):
        possible: list[tuple[float, list[DetectedBox]]] = []
        for row in rows:
            row_center = float(np.median([item.center_y for item in row]))
            row_height = float(np.median([item.height for item in row]))
            vertical_overlap = max(
                0,
                min(box.y2, max(item.y2 for item in row))
                - max(box.y1, min(item.y1 for item in row)),
            )
            min_height = min(box.height, row_height)
            same_band = vertical_overlap >= 0.30 * min_height
            close_baseline = abs(box.center_y - row_center) <= max(
                tolerance, 0.45 * max(box.height, row_height)
            )
            if same_band or close_baseline:
                possible.append((abs(box.center_y - row_center), row))
        if possible:
            min(possible, key=lambda candidate: candidate[0])[1].append(box)
        else:
            rows.append([box])

    groups = [RowGroup(tuple(sorted(row, key=lambda item: item.x1))) for row in rows]
    return sorted(groups, key=lambda row: (row.bounds[1], row.bounds[0]))


def color_evidence(roi: np.ndarray, bounds: tuple[int, int, int, int]) -> tuple[float, float]:
    """Return white/gold pixel fractions as optional clues; these never filter a box."""
    x1, y1, x2, y2 = bounds
    patch = roi[max(0, y1):min(roi.shape[0], y2), max(0, x1):min(roi.shape[1], x2)]
    if patch.size == 0:
        return 0.0, 0.0
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    area = max(1, patch.shape[0] * patch.shape[1])
    white = cv2.countNonZero(cv2.inRange(hsv, *WHITE_RANGE)) / area
    gold = cv2.countNonZero(cv2.inRange(hsv, *GOLD_RANGE)) / area
    return white, gold


def group_crop(roi: np.ndarray, row: RowGroup, padding: int = 8) -> np.ndarray:
    x1, y1, x2, y2 = row.bounds
    x1 = max(0, x1 - padding)
    y1 = max(0, y1 - padding)
    x2 = min(roi.shape[1], x2 + padding)
    y2 = min(roi.shape[0], y2 + padding)
    return roi[y1:y2, x1:x2].copy()


def leading_gold_count(roi: np.ndarray, rows: list[RowGroup]) -> int:
    """Count up to two leading gold rows: speaker, then optional title."""
    count = 0
    for row in rows[:MAX_SPEAKER_MASK_ROWS]:
        _, gold = color_evidence(roi, row.bounds)
        if gold < 0.003:
            break
        count += 1
    return count


@dataclass(frozen=True)
class DetectionJob:
    revision: int
    roi: np.ndarray
    origin: tuple[int, int, int, int]
    settings: dict[str, float | int]
    recognize: bool
    language: str


@dataclass(frozen=True)
class DetectionOutput:
    revision: int
    roi: np.ndarray
    origin: tuple[int, int, int, int]
    settings: dict[str, float | int]
    boxes: list[DetectedBox]
    rows: list[RowGroup]
    readings: list[tuple[str, float] | None]
    recognize: bool
    error: str | None = None


class LatestOnlyDetector:
    """Run expensive detection away from the GUI thread, retaining only the newest job."""

    def __init__(self, detector) -> None:
        self.detector = detector
        self.condition = threading.Condition()
        self.pending: DetectionJob | None = None
        self.completed: DetectionOutput | None = None
        self.stopping = False
        self.thread = threading.Thread(target=self.run, name="text-detector-inspector", daemon=True)
        self.thread.start()

    def submit(self, job: DetectionJob) -> None:
        with self.condition:
            self.pending = job
            self.condition.notify()

    def take_completed(self) -> DetectionOutput | None:
        with self.condition:
            output = self.completed
            self.completed = None
            return output

    def stop(self) -> None:
        with self.condition:
            self.stopping = True
            self.condition.notify_all()
        self.thread.join(timeout=2)

    def run(self) -> None:
        while True:
            with self.condition:
                while self.pending is None and not self.stopping:
                    self.condition.wait()
                if self.stopping:
                    return
                job = self.pending
                self.pending = None

            assert job is not None
            error = None
            try:
                boxes = detect_boxes(
                    self.detector,
                    job.roi,
                    float(job.settings["box_score"]),
                    float(job.settings["center_tolerance"]),
                )
                rows = group_into_rows(boxes, float(job.settings["row_tolerance"]))
                readings: list[tuple[str, float] | None] = [None] * len(rows)
            except Exception as exception:
                boxes = []
                rows = []
                readings = []
                error = str(exception)

            if error is None and job.recognize and rows:
                try:
                    from src.capture.ocr import recognise

                    gold_count = leading_gold_count(job.roi, rows)
                    read_indices = ([0] if gold_count else []) + list(range(gold_count, len(rows)))
                    detected = recognise(
                        [group_crop(job.roi, rows[index]) for index in read_indices],
                        job.language,
                    )
                    for index, item in zip(read_indices, detected):
                        readings[index] = (item.text, item.score)
                except Exception as exception:
                    error = str(exception)

            output = DetectionOutput(
                revision=job.revision,
                roi=job.roi,
                origin=job.origin,
                settings=job.settings,
                boxes=boxes,
                rows=rows,
                readings=readings,
                recognize=job.recognize,
                error=error,
            )
            with self.condition:
                self.completed = output


def draw_text_box(image: np.ndarray, box: DetectedBox, offset_y: int = 0) -> None:
    polygon = np.round(box.polygon).astype(np.int32)
    polygon[:, 1] += offset_y
    cv2.polylines(image, [polygon], True, (255, 210, 0), 1, cv2.LINE_AA)


def fit_display(image: np.ndarray, max_width: int = 1500, max_height: int = 1000) -> np.ndarray:
    height, width = image.shape[:2]
    scale = min(1.0, max_width / width, max_height / height)
    if scale >= 1.0:
        return image
    return cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)


def annotate_roi(
    roi: np.ndarray,
    boxes: list[DetectedBox],
    rows: list[RowGroup],
    readings: list[tuple[str, float] | None],
    settings: dict[str, float | int],
    model_name: str,
    recognize_enabled: bool,
) -> tuple[np.ndarray, list[tuple[float, float]]]:
    roi_view = roi.copy()
    color_stats: list[tuple[float, float]] = []
    for box in boxes:
        draw_text_box(roi_view, box)

    gold_count = leading_gold_count(roi, rows)

    for index, row in enumerate(rows):
        bounds = row.bounds
        white, gold = color_evidence(roi, bounds)
        color_stats.append((white, gold))
        role = (
            "speaker" if index == 0 and gold_count > 0
            else "title" if index == 1 and gold_count > 1
            else "text"
        )
        # The optional title is deliberately ignored like the speaker name, so both use gold.
        # `rows` is sorted from top to bottom; title is the second leading gold row.
        row_color = (0, 190, 255) if role in {"speaker", "title"} else (50, 255, 50)
        x1, y1, x2, y2 = bounds
        cv2.rectangle(roi_view, (x1, y1), (x2, y2), row_color, 2)
        label = f"{role} {index + 1} | {len(row.boxes)} box(es) | det {row.score:.2f} | W {white:.0%} G {gold:.0%}"
        reading = readings[index]
        if reading is not None:
            label += f" | {reading[0][:32]}"
        cv2.putText(roi_view, label[:125], (x1, max(18, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.48, row_color, 1, cv2.LINE_AA)

    banner = np.zeros((42, roi_view.shape[1], 3), dtype=np.uint8)
    mode = "ON" if recognize_enabled else "off (press R)"
    status = (
        f"{model_name} | {len(boxes)} boxes/{len(rows)} rows | "
        f"ROI {float(settings['left']):.1%}-{float(settings['right']):.1%},"
        f"{float(settings['top']):.1%}-{float(settings['bottom']):.1%} | "
        f"score {float(settings['box_score']):.3f} row tol {float(settings['row_tolerance']):.3f} "
        f"center tol {float(settings['center_tolerance']):.3f} | "
        f"OCR {mode} | Space freeze R OCR S save Q quit"
    )
    cv2.putText(banner, status[:180], (10, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (240, 240, 240), 1, cv2.LINE_AA)
    roi_view = cv2.vconcat((banner, roi_view))
    return roi_view, color_stats


def pending_roi(
    roi: np.ndarray,
    settings: dict[str, float | int],
    model_name: str,
    recognize_enabled: bool,
) -> np.ndarray:
    """Show crop changes immediately while the background detector catches up."""
    banner = np.zeros((42, roi.shape[1], 3), dtype=np.uint8)
    mode = "ON" if recognize_enabled else "off (press R)"
    status = (
        f"{model_name} | detecting... | ROI {float(settings['left']):.1%}-"
        f"{float(settings['right']):.1%}, {float(settings['top']):.1%}-"
        f"{float(settings['bottom']):.1%} | OCR {mode} | Space freeze R OCR Q quit"
    )
    cv2.putText(banner, status[:180], (10, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (240, 240, 240), 1, cv2.LINE_AA)
    return cv2.vconcat((banner, roi))


def parameter_key(settings: dict[str, float | int], recognize_enabled: bool, language: str) -> tuple:
    """A stable key for deciding whether old detections still match the current controls."""
    return (
        *(round(float(settings[key]), 6) for key in (
            "left", "right", "top", "bottom", "box_score", "row_tolerance", "center_tolerance"
        )),
        int(settings["width"]),
        int(settings["height"]),
        recognize_enabled,
        language,
    )


def save_view(
    roi_view: np.ndarray,
    frame_size: tuple[int, int],
    roi_origin: tuple[int, int, int, int],
    boxes: list[DetectedBox],
    rows: list[RowGroup],
    readings: list[tuple[str, float] | None],
    settings: dict[str, float | int],
    model_name: str,
    output_dir: Path,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    image_path = output_dir / f"{stamp}_detector_roi.png"
    cv2.imwrite(str(image_path), roi_view)
    print(f"Saved {image_path}")

    data = {
        "time": datetime.now().astimezone().isoformat(),
        "model": model_name,
        "capture_size": {"width": frame_size[0], "height": frame_size[1]},
        "roi_xyxy": list(roi_origin),
        "settings": settings,
        "boxes": [
            {
                "polygon": np.round(box.polygon, 2).tolist(),
                "xyxy": [box.x1, box.y1, box.x2, box.y2],
                "score": box.score,
            }
            for box in boxes
        ],
        "rows": [
            {
                "xyxy": list(row.bounds),
                "box_indices": [
                    index for index, box in enumerate(boxes) if any(box is member for member in row.boxes)
                ],
                "score": row.score,
                "ocr_text": None if readings[i] is None else readings[i][0],
                "ocr_score": None if readings[i] is None else readings[i][1],
            }
            for i, row in enumerate(rows)
        ],
    }
    metadata_path = output_dir / f"{stamp}_detections.json"
    metadata_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {metadata_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Live PP-OCRv6 text detector and row-grouping inspector.")
    parser.add_argument(
        "--model",
        choices=("medium", "small"),
        default="medium",
        help="PP-OCRv6 detector tier (default: medium, higher accuracy)",
    )
    parser.add_argument("--fps", type=float, default=4.0, help="target detector refresh rate (default: 4 FPS)")
    parser.add_argument("--language", choices=tuple(sorted(BY_CODE)), default="en", help="language for optional OCR reading")
    parser.add_argument("--recognize", action="store_true", help="start with the existing text recognizer enabled")
    parser.add_argument("--save-dir", type=Path, default=Path("text_detector_debug"), help="where S saves views and detection JSON")
    args = parser.parse_args()
    if args.fps <= 0:
        parser.error("--fps must be greater than zero")

    pid = get_genshin_pid()
    if pid is None:
        print("Genshin Impact is not running.")
        return 1

    model_name = f"PP-OCRv6_{args.model}_det"
    print(f"Loading {model_name} with ONNX Runtime on CPU. The first run may download model files.")
    try:
        from paddleocr import TextDetection

        detector = TextDetection(model_name=model_name, engine="onnxruntime", device="cpu")
    except Exception as error:
        print(f"Could not load {model_name}: {error}")
        return 1

    roi_window_name = "Selected dialogue ROI - detector boxes and grouped rows"
    cv2.namedWindow(roi_window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(roi_window_name, 1200, 700)
    create_controls(roi_window_name)

    runner = LatestOnlyDetector(detector)
    recognize_enabled = args.recognize
    frozen = False
    frame: np.ndarray | None = None
    frame_number = 0
    last_capture_at = 0.0
    frame_delay = 1.0 / args.fps
    revision = 0
    last_job_key: tuple | None = None
    active_parameter_key: tuple | None = None
    current_output: DetectionOutput | None = None
    display: np.ndarray | None = None
    last_error = ""
    print("Live detector inspector running.")
    print("The single ROI window has fine-step sliders for crop, score, row grouping, and center tolerance.")
    print("Keys: Space freeze/unfreeze | R toggle current OCR recognizer | S save | Q/Esc quit")
    try:
        while True:
            now = time.monotonic()
            if frame is None or (not frozen and now - last_capture_at >= frame_delay):
                last_capture_at = now
                window = find_game_window(pid)
                if window is None:
                    if last_error != "Genshin window not found":
                        print("Genshin window not found; waiting for it to reappear.")
                        last_error = "Genshin window not found"
                else:
                    captured = snapshot(window.id)
                    if captured is None:
                        error = "Window snapshot failed. Check Screen Recording permission for the app running this script."
                        if last_error != error:
                            print(error)
                            last_error = error
                    else:
                        frame = captured
                        frame_number += 1
                        last_error = ""
            if frame is None:
                cv2.waitKey(10)
                continue

            settings = current_settings(frame, roi_window_name)
            roi, roi_origin = crop_roi(frame, settings)
            if roi.size == 0:
                cv2.waitKey(10)
                continue

            config_key = parameter_key(settings, recognize_enabled, args.language)
            if config_key != active_parameter_key:
                active_parameter_key = config_key
                current_output = None
                display = pending_roi(roi, settings, model_name, recognize_enabled)

            job_key = (frame_number, config_key)
            if job_key != last_job_key:
                revision += 1
                runner.submit(
                    DetectionJob(
                        revision=revision,
                        roi=roi.copy(),
                        origin=roi_origin,
                        settings=dict(settings),
                        recognize=recognize_enabled,
                        language=args.language,
                    )
                )
                last_job_key = job_key

            output = runner.take_completed()
            if output is not None:
                output_key = parameter_key(output.settings, output.recognize, args.language)
                if output_key == active_parameter_key:
                    current_output = output
                    display, _ = annotate_roi(
                        output.roi,
                        output.boxes,
                        output.rows,
                        output.readings,
                        output.settings,
                        model_name,
                        output.recognize,
                    )
                    if output.error and output.error != last_error:
                        print(f"Detector/OCR error: {output.error}")
                        last_error = output.error
                    elif not output.error:
                        last_error = ""

            if display is not None:
                cv2.imshow(roi_window_name, fit_display(display))

            key = cv2.waitKey(10) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("r"):
                recognize_enabled = not recognize_enabled
            elif key == ord(" "):
                frozen = not frozen
                print("Frame frozen; adjust sliders to compare the same image." if frozen else "Live capture resumed.")
            elif key == ord("s"):
                if current_output is None or parameter_key(
                    current_output.settings, current_output.recognize, args.language
                ) != active_parameter_key:
                    print("Wait for the current ROI detection to finish before saving.")
                else:
                    saved_view, _ = annotate_roi(
                        current_output.roi,
                        current_output.boxes,
                        current_output.rows,
                        current_output.readings,
                        current_output.settings,
                        model_name,
                        current_output.recognize,
                    )
                    save_view(
                        saved_view,
                        (int(settings["width"]), int(settings["height"])),
                        current_output.origin,
                        current_output.boxes,
                        current_output.rows,
                        current_output.readings,
                        current_output.settings,
                        model_name,
                        args.save_dir,
                    )
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
