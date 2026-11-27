#!/usr/bin/env python3
"""Show the live Genshin capture ROI and the line crops passed to OCR.

Run from the project root:
    uv run python scripts/inspect_ocr_roi.py

The first window outlines the full ROI on the game window. The second shows that cropped
region with the detected speaker and subtitle rows. The third shows the exact monochrome
line crops supplied to the OCR recognizer. Press Q or Esc to quit; press S to save the views.
This script visualizes capture and crop selection; it does not load or run the OCR model.
"""

from __future__ import annotations

import argparse
import sys
import time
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
    LINE_PADDING,
    MAX_SPOKEN_LINES,
    DialogueArea,
    LineBox,
    cluster_spoken_rows,
    crop_line,
    cut_strip,
    find_dialogue_rows,
    find_lines,
    find_speaker_lines,
)
from src.macos.game_window import GameWindow, find_game_window, snapshot
from src.macos.genshin_app import get_genshin_pid


def detected_rows(strip: np.ndarray) -> tuple[DialogueArea, list[LineBox], list[LineBox]]:
    """Use the same masks and row-finding functions as the capture worker."""
    area = DialogueArea.from_strip(strip)
    min_y = int(area.white.shape[0] * 0.22)
    spoken = find_dialogue_rows(area.white, MAX_SPOKEN_LINES, min_y=min_y)
    if not spoken:
        spoken = find_lines(area.white, MAX_SPOKEN_LINES, min_y=min_y)
    spoken = cluster_spoken_rows(spoken, area.white.shape[1], area.white.shape[0])
    text_top = min((box.y1 for box in spoken), default=None)
    speakers = find_speaker_lines(area.gold, text_top=text_top)
    speaker_center = (speakers[0].x1 + speakers[0].x2) / 2 if speakers else None
    spoken = cluster_spoken_rows(
        spoken, area.white.shape[1], area.white.shape[0], speaker_center
    )
    return area, speakers, spoken


def scale_box(box: LineBox, source: np.ndarray, target: np.ndarray) -> tuple[int, int, int, int]:
    """Map a working-resolution box back onto its original capture crop."""
    sx = target.shape[1] / source.shape[1]
    sy = target.shape[0] / source.shape[0]
    return (
        round(box.x1 * sx),
        round(box.y1 * sy),
        round(box.x2 * sx),
        round(box.y2 * sy),
    )


def draw_box(image: np.ndarray, box: tuple[int, int, int, int], color, label: str = "") -> None:
    x1, y1, x2, y2 = box
    cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)
    if label:
        cv2.putText(
            image,
            label,
            (x1, max(18, y1 - 5)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )


def crop_montage(crops: list[tuple[str, np.ndarray]]) -> np.ndarray:
    """Enlarge the exact binary crops passed to the recognizer for easy inspection."""
    if not crops:
        image = np.zeros((180, 900, 3), dtype=np.uint8)
        cv2.putText(
            image,
            "No speaker or subtitle rows detected in this frame",
            (24, 90),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (230, 230, 230),
            2,
            cv2.LINE_AA,
        )
        return image

    target_width = 1100
    panels: list[np.ndarray] = []
    for label, crop in crops:
        if crop.size == 0:
            continue
        scale = max(1, target_width // max(1, crop.shape[1]))
        enlarged = cv2.resize(
            crop,
            (crop.shape[1] * scale, crop.shape[0] * scale),
            interpolation=cv2.INTER_NEAREST,
        )
        if enlarged.ndim == 2:
            enlarged = cv2.cvtColor(enlarged, cv2.COLOR_GRAY2BGR)
        header = np.zeros((30, enlarged.shape[1], 3), dtype=np.uint8)
        cv2.putText(header, label, (10, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 230, 255), 1, cv2.LINE_AA)
        panels.append(np.vstack((header, enlarged)))
    if not panels:
        return crop_montage([])

    max_width = max(panel.shape[1] for panel in panels)
    padded = [cv2.copyMakeBorder(panel, 0, 0, 0, max_width - panel.shape[1], cv2.BORDER_CONSTANT) for panel in panels]
    return cv2.vconcat(padded)


def make_views(frame: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build full-window, ROI, and exact OCR-input views for one capture."""
    roi = cut_strip(frame)
    area, speaker_boxes, spoken_boxes = detected_rows(roi)
    full_view = frame.copy()
    roi_view = roi.copy()

    full_h, full_w = frame.shape[:2]
    rx1, rx2 = int(full_w * AREA_LEFT), int(full_w * AREA_RIGHT)
    ry1, ry2 = int(full_h * AREA_TOP), int(full_h * AREA_BOTTOM)
    roi_color = (0, 230, 255)
    cv2.rectangle(full_view, (rx1, ry1), (rx2, ry2), roi_color, 3)
    cv2.putText(
        full_view,
        f"OCR ROI: x {AREA_LEFT:.0%}-{AREA_RIGHT:.0%}, y {AREA_TOP:.0%}-{AREA_BOTTOM:.0%}",
        (rx1, max(28, ry1 - 10)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        roi_color,
        2,
        cv2.LINE_AA,
    )

    model_crops: list[tuple[str, np.ndarray]] = []
    for index, box in enumerate(speaker_boxes, start=1):
        local = scale_box(box, area.gold, roi)
        draw_box(roi_view, local, (0, 190, 255), f"speaker candidate {index}")
        draw_box(full_view, (rx1 + local[0], ry1 + local[1], rx1 + local[2], ry1 + local[3]), (0, 190, 255))
        model_crops.append((f"speaker candidate {index} crop (+{LINE_PADDING}px padding)", crop_line(area.gold, box)))

    for index, box in enumerate(spoken_boxes, start=1):
        local = scale_box(box, area.white, roi)
        draw_box(roi_view, local, (0, 255, 80), f"subtitle row {index}")
        draw_box(full_view, (rx1 + local[0], ry1 + local[1], rx1 + local[2], ry1 + local[3]), (0, 255, 80))
        model_crops.append((f"subtitle row {index} crop (+{LINE_PADDING}px padding)", crop_line(area.white, box)))

    return full_view, roi_view, crop_montage(model_crops)


def fit_for_display(image: np.ndarray, max_width: int = 1500, max_height: int = 1000) -> np.ndarray:
    """Shrink large Retina captures to fit the desktop without enlarging small crops."""
    height, width = image.shape[:2]
    scale = min(1.0, max_width / width, max_height / height)
    if scale >= 1.0:
        return image
    return cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)


def save_views(views: tuple[np.ndarray, np.ndarray, np.ndarray], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    for name, image in zip(("full_roi", "cropped_roi", "ocr_inputs"), views):
        path = output_dir / f"{stamp}_{name}.png"
        if not cv2.imwrite(str(path), image):
            print(f"Could not save {path}")
        else:
            print(f"Saved {path}")


def capture_window(pid: int) -> tuple[GameWindow | None, np.ndarray | None]:
    window = find_game_window(pid)
    if window is None:
        return None, None
    return window, snapshot(window.id)


def main() -> int:
    parser = argparse.ArgumentParser(description="Visualize the live Genshin OCR ROI and OCR input crops.")
    parser.add_argument("--fps", type=float, default=20.0, help="capture refresh rate (default: 20 FPS)")
    parser.add_argument("--save-dir", type=Path, default=Path("ocr_roi_debug"), help="folder used when S is pressed")
    args = parser.parse_args()
    if args.fps <= 0:
        parser.error("--fps must be greater than zero")
    frame_delay = 1.0 / args.fps

    pid = get_genshin_pid()
    if pid is None:
        print("Genshin Impact is not running.")
        return 1

    names = ("Full Genshin Window - ROI and detected crops", "Cropped OCR ROI - detected rows", "OCR model input crops")
    for name in names:
        cv2.namedWindow(name, cv2.WINDOW_NORMAL)
    print("Live ROI inspector running. Press Q/Esc to quit; press S to save the current views.")
    print(f"ROI fractions: x={AREA_LEFT:.2f}..{AREA_RIGHT:.2f}, y={AREA_TOP:.2f}..{AREA_BOTTOM:.2f}; refresh={args.fps:g} FPS")

    try:
        while True:
            started = time.monotonic()
            window, frame = capture_window(pid)
            if window is None:
                print("Genshin window not found; waiting for it to reappear.")
                time.sleep(0.5)
                continue
            if frame is None:
                print("Window snapshot failed. Check Screen Recording permission for the app running this script.")
                time.sleep(0.5)
                continue

            views = make_views(frame)
            for name, view in zip(names, views):
                cv2.imshow(name, fit_for_display(view))

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("s"):
                save_views(views, args.save_dir)

            remaining = frame_delay - (time.monotonic() - started)
            if remaining > 0:
                time.sleep(remaining)
    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
