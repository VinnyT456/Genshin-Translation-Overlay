#!/usr/bin/env python3
"""Interactive HSV range tuner for Genshin speaker (gold) and dialogue text (white).

Usage:
    uv run python scripts/tune_hsv.py                     # grabs live Genshin window (or demo frame)
    uv run python scripts/tune_hsv.py path/to/frame.png   # loads a screenshot
    uv run python scripts/tune_hsv.py --crop-off img.png  # load an already-cropped strip

How to tune quickly:
    1. Grab a live Genshin dialogue frame (or open a screenshot).
    2. Select "Sample: Speaker (Gold)" and click/drag across several gold speaker letters,
       then click "Fit Sliders to Samples".
    3. Select "Sample: Dialogue (White)" and click/drag across several white dialogue letters,
       then click "Fit Sliders to Samples".
    4. Fine-tune the H / S / V sliders while watching the live Gold & White masks and detected
       bounding boxes (gold = speaker, green = spoken lines).
    5. Copy the generated `GOLD_RANGE` / `WHITE_RANGE` snippet into `src/capture/dialogue.py`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QImage, QPixmap  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.capture.languages import LANGUAGES, choices as language_choices, normalise  # noqa: E402
from src.capture.dialogue import (  # noqa: E402
    AREA_BOTTOM,
    AREA_TOP,
    GOLD_RANGE,
    MAX_ROW_GAP,
    MAX_SPEAKER_LINES,
    MAX_SPOKEN_LINES_FINAL,
    SPEAKER_LINE_CANDIDATES,
    WHITE_RANGE,
    WORK_HEIGHT,
    LineBox,
    crop_line,
    cut_strip,
    find_lines,
)


def normalise_strip(strip: np.ndarray) -> np.ndarray:
    """Scale `strip` to the same working resolution `DialogueArea.from_strip` uses."""
    window_height = strip.shape[0] / (AREA_BOTTOM - AREA_TOP)
    scale = WORK_HEIGHT / window_height
    if abs(scale - 1) > 0.02:
        return cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return strip.copy()


def demo_strip() -> np.ndarray:
    """Synthetic fallback strip when Genshin is not running and no file was passed."""
    frame = np.zeros((870, 1350, 3), np.uint8)
    frame[:] = (42, 36, 32)
    cv2.putText(frame, "Sara", (615, 692), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (60, 200, 240), 2, cv2.LINE_AA)
    cv2.putText(
        frame,
        "Welcome to Good Hunter. How can I help you?",
        (320, 758),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (245, 245, 245),
        2,
        cv2.LINE_AA,
    )
    return normalise_strip(cut_strip(frame))


def grab_live_genshin() -> tuple[np.ndarray | None, str]:
    """Capture the current Genshin window frame if running on macOS."""
    try:
        from src.macos.game_window import find_game_window, snapshot
        from src.macos.genshin_app import get_genshin_pid

        pid = get_genshin_pid()
        if pid is None:
            return None, "Genshin Impact is not running."
        win = find_game_window(pid)
        if win is None:
            return None, "Genshin is running, but no capturable window was found."
        frame = snapshot(win.id)
        if frame is None:
            return None, "Snapshot returned None (check Screen Recording permission)."
        return frame, f"Captured Genshin window ({frame.shape[1]}x{frame.shape[0]})"
    except Exception as exc:
        return None, f"Live capture failed: {exc}"


def bgr_to_pixmap(bgr: np.ndarray) -> QPixmap:
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def mask_to_pixmap(mask: np.ndarray) -> QPixmap:
    h, w = mask.shape[:2]
    qimg = QImage(mask.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
    return QPixmap.fromImage(qimg)


class ClickableImage(QLabel):
    """Displays the BGR strip at 1:1 work pixels and reports clicked/dragged pixel coordinates."""

    def __init__(self, on_pixel) -> None:
        super().__init__()
        self._on_pixel = on_pixel
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _emit_pos(self, event) -> None:
        pos = event.position().toPoint()
        self._on_pixel(pos.x(), pos.y())

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._emit_pos(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._emit_pos(event)


class RangeEditor(QGroupBox):
    """Six linked slider + spinbox pairs for one HSV `(lower, upper)` pair."""

    CHANNELS = (
        ("H min", 0, 179),
        ("S min", 0, 255),
        ("V min", 0, 255),
        ("H max", 0, 179),
        ("S max", 0, 255),
        ("V max", 0, 255),
    )

    def __init__(self, title: str, lower: np.ndarray, upper: np.ndarray, on_change) -> None:
        super().__init__(title)
        self._on_change = on_change
        self._updating = False
        self.sliders: list[QSlider] = []
        self.spins: list[QSpinBox] = []

        defaults = [*map(int, lower), *map(int, upper)]
        grid = QGridLayout(self)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)

        for row, ((label, lo, hi), value) in enumerate(zip(self.CHANNELS, defaults)):
            lbl = QLabel(label)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(value)
            spin = QSpinBox()
            spin.setRange(lo, hi)
            spin.setValue(value)

            slider.valueChanged.connect(lambda v, r=row: self._sync(r, v))
            spin.valueChanged.connect(lambda v, r=row: self._sync(r, v))

            grid.addWidget(lbl, row, 0)
            grid.addWidget(slider, row, 1)
            grid.addWidget(spin, row, 2)
            self.sliders.append(slider)
            self.spins.append(spin)

    def _sync(self, row: int, value: int) -> None:
        if self._updating:
            return
        self._updating = True
        self.sliders[row].setValue(value)
        self.spins[row].setValue(value)
        # Keep min <= max per channel (0<->3, 1<->4, 2<->5).
        if row < 3 and value > self.spins[row + 3].value():
            self.sliders[row + 3].setValue(value)
            self.spins[row + 3].setValue(value)
        elif row >= 3 and value < self.spins[row - 3].value():
            self.sliders[row - 3].setValue(value)
            self.spins[row - 3].setValue(value)
        self._updating = False
        self._on_change()

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        vals = [s.value() for s in self.spins]
        return np.array(vals[:3], dtype=np.uint8), np.array(vals[3:], dtype=np.uint8)

    def set_bounds(self, lower: list[int] | np.ndarray, upper: list[int] | np.ndarray) -> None:
        self._updating = True
        for i, val in enumerate([*map(int, lower), *map(int, upper)]):
            lo, hi = self.CHANNELS[i][1], self.CHANNELS[i][2]
            clamped = max(lo, min(hi, val))
            self.sliders[i].setValue(clamped)
            self.spins[i].setValue(clamped)
        self._updating = False
        self._on_change()


class HsvTunerWindow(QMainWindow):
    def __init__(
        self,
        initial_frame: np.ndarray,
        *,
        crop_dialogue: bool = True,
        language: str = "en",
        status: str = "",
    ) -> None:
        super().__init__()
        self.setWindowTitle("Genshin Dialogue Translator — HSV Range Tuner")
        self.resize(1240, 860)

        self.raw_frame = initial_frame
        self.gold_samples: list[tuple[int, int, int]] = []
        self.white_samples: list[tuple[int, int, int]] = []
        self.strip = np.zeros((10, 10, 3), np.uint8)
        self.hsv = np.zeros((10, 10, 3), np.uint8)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # --- Top toolbar ---
        toolbar = QHBoxLayout()
        grab_btn = QPushButton("Grab Genshin Window")
        grab_btn.clicked.connect(self.on_grab_live)
        open_btn = QPushButton("Open Screenshot…")
        open_btn.clicked.connect(self.on_open_file)
        self.crop_check = QCheckBox("Crop dialogue region (75%–97% height)")
        self.crop_check.setChecked(crop_dialogue)
        self.crop_check.toggled.connect(self._rebuild_strip)

        self.sample_gold_radio = QRadioButton("Sample: Speaker (Gold)")
        self.sample_gold_radio.setChecked(True)
        self.sample_white_radio = QRadioButton("Sample: Dialogue (White)")
        fit_btn = QPushButton("Fit Sliders to Samples")
        fit_btn.clicked.connect(self.on_fit_samples)
        clear_samples_btn = QPushButton("Clear Samples")
        clear_samples_btn.clicked.connect(self.on_clear_samples)
        reset_btn = QPushButton("Reset Defaults")
        reset_btn.clicked.connect(self.on_reset_defaults)
        self.lang_combo = QComboBox()
        target_lang = normalise(language)
        for code, name in language_choices():
            self.lang_combo.addItem(f"{name} ({code})", code)
            if code == target_lang:
                self.lang_combo.setCurrentIndex(self.lang_combo.count() - 1)
        ocr_btn = QPushButton("Test OCR")
        ocr_btn.clicked.connect(self.on_test_ocr)
        copy_btn = QPushButton("Copy Code")
        copy_btn.clicked.connect(self.on_copy_code)

        for widget in (
            grab_btn,
            open_btn,
            self.crop_check,
            self.sample_gold_radio,
            self.sample_white_radio,
            fit_btn,
            clear_samples_btn,
            reset_btn,
            self.lang_combo,
            ocr_btn,
            copy_btn,
        ):
            toolbar.addWidget(widget)
        toolbar.addStretch(1)
        root.addLayout(toolbar)

        self.info_label = QLabel(status or "Click/drag on speaker or dialogue letters to sample HSV values.")
        root.addWidget(self.info_label)

        # --- Sliders row ---
        sliders_row = QHBoxLayout()
        self.gold_editor = RangeEditor("Speaker — GOLD_RANGE", GOLD_RANGE[0], GOLD_RANGE[1], self.refresh)
        self.white_editor = RangeEditor("Dialogue Text — WHITE_RANGE", WHITE_RANGE[0], WHITE_RANGE[1], self.refresh)
        sliders_row.addWidget(self.gold_editor)
        sliders_row.addWidget(self.white_editor)

        self.code_box = QPlainTextEdit()
        self.code_box.setReadOnly(True)
        self.code_box.setMaximumHeight(150)
        sliders_row.addWidget(self.code_box, stretch=1)
        root.addLayout(sliders_row)

        # --- Image & masks scroll area ---
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        previews = QWidget()
        pv_layout = QVBoxLayout(previews)

        self.orig_title = QLabel("Original Strip + Detected Boxes (Gold = Speaker, Green = Spoken Lines) — Click letters to sample:")
        self.orig_view = ClickableImage(self.on_sample_pixel)
        self.gold_title = QLabel("Gold Mask (Speaker)")
        self.gold_view = QLabel()
        self.gold_view.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.white_title = QLabel("White Mask (Dialogue Text)")
        self.white_view = QLabel()
        self.white_view.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        for w in (
            self.orig_title,
            self.orig_view,
            self.gold_title,
            self.gold_view,
            self.white_title,
            self.white_view,
        ):
            pv_layout.addWidget(w)
        pv_layout.addStretch(1)
        scroll.setWidget(previews)
        root.addWidget(scroll, stretch=1)

        self._rebuild_strip()

    def _rebuild_strip(self) -> None:
        if self.crop_check.isChecked():
            self.strip = normalise_strip(cut_strip(self.raw_frame))
        else:
            self.strip = self.raw_frame.copy()
        self.hsv = cv2.cvtColor(self.strip, cv2.COLOR_BGR2HSV)
        self.refresh()

    def current_masks_and_boxes(self) -> tuple[np.ndarray, np.ndarray, list[LineBox], list[LineBox]]:
        gold_lo, gold_hi = self.gold_editor.bounds()
        white_lo, white_hi = self.white_editor.bounds()
        gold_mask = cv2.inRange(self.hsv, gold_lo, gold_hi)
        white_mask = cv2.inRange(self.hsv, white_lo, white_hi)

        speaker_boxes = find_lines(gold_mask, SPEAKER_LINE_CANDIDATES)[:MAX_SPEAKER_LINES]
        min_y = speaker_boxes[0].y2 - 2 if speaker_boxes else 0
        raw_spoken = find_lines(white_mask, MAX_SPOKEN_LINES_FINAL, min_y=min_y)
        spoken_boxes: list[LineBox] = []
        for box in raw_spoken:
            if spoken_boxes and box.y1 - spoken_boxes[-1].y2 > MAX_ROW_GAP:
                break
            spoken_boxes.append(box)
        return gold_mask, white_mask, speaker_boxes, spoken_boxes

    def refresh(self) -> None:
        gold_mask, white_mask, speaker_boxes, spoken_boxes = self.current_masks_and_boxes()
        overlay = self.strip.copy()
        for box in speaker_boxes:
            cv2.rectangle(overlay, (box.x1, box.y1), (box.x2, box.y2), (0, 215, 255), 2)
        for box in spoken_boxes:
            cv2.rectangle(overlay, (box.x1, box.y1), (box.x2, box.y2), (80, 230, 80), 2)

        self.orig_view.setPixmap(bgr_to_pixmap(overlay))
        self.gold_view.setPixmap(mask_to_pixmap(gold_mask))
        self.white_view.setPixmap(mask_to_pixmap(white_mask))

        gold_px = int(cv2.countNonZero(gold_mask))
        white_px = int(cv2.countNonZero(white_mask))
        self.gold_title.setText(f"Gold Mask (Speaker) — {gold_px} px, {len(speaker_boxes)} box(es)")
        self.white_title.setText(f"White Mask (Dialogue Text) — {white_px} px, {len(spoken_boxes)} box(es)")

        g_lo, g_hi = self.gold_editor.bounds()
        w_lo, w_hi = self.white_editor.bounds()
        snippet = (
            f"# Paste into src/capture/dialogue.py:\n"
            f"WHITE_RANGE = (np.array({w_lo.tolist()}), np.array({w_hi.tolist()}))\n"
            f"GOLD_RANGE = (np.array({g_lo.tolist()}), np.array({g_hi.tolist()}))"
        )
        self.code_box.setPlainText(snippet)

    def on_sample_pixel(self, x: int, y: int) -> None:
        h_img, w_img = self.hsv.shape[:2]
        if not (0 <= x < w_img and 0 <= y < h_img):
            return
        h, s, v = (int(c) for c in self.hsv[y, x])
        target = self.gold_samples if self.sample_gold_radio.isChecked() else self.white_samples
        label = "Gold" if self.sample_gold_radio.isChecked() else "White"
        target.append((h, s, v))
        arr = np.array(target)
        lo = arr.min(axis=0).tolist()
        hi = arr.max(axis=0).tolist()
        self.info_label.setText(
            f"[{label}] clicked ({x}, {y}) -> HSV=({h}, {s}, {v}) | "
            f"{len(target)} samples min={lo} max={hi} (click 'Fit Sliders to Samples' to apply)"
        )

    def on_fit_samples(self) -> None:
        is_gold = self.sample_gold_radio.isChecked()
        samples = self.gold_samples if is_gold else self.white_samples
        if not samples:
            self.info_label.setText("Click on several letters in the top image first to collect HSV samples.")
            return
        arr = np.array(samples)
        # Add a small tolerance margin around the sampled character pixels.
        margin = np.array([5, 20, 20]) if is_gold else np.array([10, 15, 20])
        lo = np.maximum([0, 0, 0], arr.min(axis=0) - margin)
        hi = np.minimum([179, 255, 255], arr.max(axis=0) + margin)
        if not is_gold:
            # White dialogue is achromatic: allow full hue circle so slight warm/cool tint still matches.
            lo[0], hi[0] = 0, 179
        editor = self.gold_editor if is_gold else self.white_editor
        editor.set_bounds(lo, hi)
        self.info_label.setText(f"Applied fitted {'Gold' if is_gold else 'White'} HSV range: {lo.tolist()} .. {hi.tolist()}")

    def on_clear_samples(self) -> None:
        self.gold_samples.clear()
        self.white_samples.clear()
        self.info_label.setText("Cleared collected HSV samples.")

    def on_reset_defaults(self) -> None:
        self.gold_editor.set_bounds(GOLD_RANGE[0], GOLD_RANGE[1])
        self.white_editor.set_bounds(WHITE_RANGE[0], WHITE_RANGE[1])
        self.info_label.setText("Reset sliders to current defaults from src/capture/dialogue.py.")

    def on_grab_live(self) -> None:
        frame, msg = grab_live_genshin()
        if frame is not None:
            self.raw_frame = frame
            self._rebuild_strip()
        self.info_label.setText(msg)

    def on_open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Genshin Screenshot",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if not path:
            return
        img = cv2.imread(path)
        if img is None:
            self.info_label.setText(f"Could not load image: {path}")
            return
        self.raw_frame = img
        # Heuristic: pre-cropped strips are wide & short (width / height > 3.2).
        self.crop_check.setChecked(img.shape[1] / max(1, img.shape[0]) < 3.2)
        self._rebuild_strip()
        self.info_label.setText(f"Loaded {path} ({img.shape[1]}x{img.shape[0]})")

    def on_test_ocr(self) -> None:
        from src.capture import ocr

        lang = str(self.lang_combo.currentData() or "en")
        gold_mask, white_mask, speaker_boxes, spoken_boxes = self.current_masks_and_boxes()
        if not speaker_boxes and not spoken_boxes:
            self.info_label.setText("OCR: no speaker or dialogue boxes detected with current HSV ranges.")
            return
        try:
            sp = ocr.recognise([crop_line(gold_mask, b) for b in speaker_boxes], lang) if speaker_boxes else []
            tx = ocr.recognise([crop_line(white_mask, b) for b in spoken_boxes], lang) if spoken_boxes else []
        except Exception as exc:
            self.info_label.setText(f"OCR error ({lang}): {exc}")
            return
        sp_txt = " | ".join(f"{r.text!r} ({r.score:.2f})" for r in sp) or "<none>"
        tx_txt = " | ".join(f"{r.text!r} ({r.score:.2f})" for r in tx) or "<none>"
        self.info_label.setText(f"[{lang}] OCR Speaker: {sp_txt}   ||   Dialogue: {tx_txt}")

    def on_copy_code(self) -> None:
        QGuiApplication.clipboard().setText(self.code_box.toPlainText())
        self.info_label.setText("Copied WHITE_RANGE and GOLD_RANGE to clipboard.")

    def closeEvent(self, event) -> None:
        print("\n" + self.code_box.toPlainText(), flush=True)
        super().closeEvent(event)


def default_game_language() -> str:
    try:
        from src.models.settings import SettingsStore

        return SettingsStore().current.source_language
    except Exception:
        return "en"


def main() -> int:
    valid_codes = [lang.code for lang in LANGUAGES]
    parser = argparse.ArgumentParser(description="Tune lower/upper HSV ranges for Genshin speaker & dialogue OCR.")
    parser.add_argument("image", nargs="?", type=Path, help="optional screenshot path (otherwise grabs Genshin live)")
    parser.add_argument(
        "--lang",
        default=default_game_language(),
        choices=valid_codes,
        help="game language for 'Test OCR' (defaults to your saved Game language)",
    )
    parser.add_argument("--crop-off", action="store_true", help="treat input image as an already-cropped dialogue strip")
    args = parser.parse_args()

    crop_dialogue = not args.crop_off
    status = ""
    frame: np.ndarray | None = None

    if args.image is not None:
        frame = cv2.imread(str(args.image))
        if frame is None:
            print(f"Could not read image: {args.image}", file=sys.stderr)
            return 1
        if not args.crop_off and frame.shape[1] / max(1, frame.shape[0]) >= 3.2:
            crop_dialogue = False
        status = f"Loaded {args.image} ({frame.shape[1]}x{frame.shape[0]})"
    else:
        frame, status = grab_live_genshin()
        if frame is None:
            frame = demo_strip()
            crop_dialogue = False
            status = f"{status} Showing synthetic demo strip — open a screenshot or launch Genshin and click 'Grab Genshin Window'."

    app = QApplication(sys.argv)
    win = HsvTunerWindow(frame, crop_dialogue=crop_dialogue, language=args.lang, status=status)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
