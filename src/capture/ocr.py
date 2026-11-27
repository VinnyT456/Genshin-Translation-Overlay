"""PaddleOCR text recognition, loaded once per model and shared between threads.

This module handles OCR recognition. `capture.text_detector` locates text boxes and groups
them into rows; HSV masks provide the speaker/title cue and a cheap dialogue pre-check.

Which model is used depends on the game's text language (see `capture.languages`): there
are four different ones, and a model is built the first time its language is needed.

The rest of the app uses:
    load(language)                  - build the recognizer ahead of time
    recognise(lines, language)      - read cropped single-line images
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from src.capture.languages import DEFAULT_LANGUAGE, get_ocr_model

# Building a model from two threads at once, or running two predictions at the same time,
# can deadlock onnxruntime. One lock guards construction, the other guards each prediction.
build_lock = threading.Lock()
predict_lock = threading.Lock()


@dataclass(frozen=True)
class Recognised:
    """The text read from one cropped line image."""

    text: str
    score: float  # recognition confidence, 0..1


# One engine per distinct model. There are four models in total, so all of them can stay loaded.
@lru_cache(maxsize=4)
def create_engine(model_name: str):
    """Build the recognition model called `model_name`. Cached, so every caller shares it."""
    # Imported here because paddleocr is slow to import; the HUD can open before it finishes.
    from paddleocr import TextRecognition

    return TextRecognition(
        model_name=model_name,
        engine="onnxruntime",
        device="cpu",
    )


def load(language: str = DEFAULT_LANGUAGE) -> None:
    """Load the model for `language` now, so the first real `recognise` does not stall for seconds."""
    with build_lock:
        create_engine(get_ocr_model(language))


def recognise(lines: list[np.ndarray], language: str = DEFAULT_LANGUAGE) -> list[Recognised]:
    """Read the text in each image of `lines`; every image must hold exactly one text line.

    The result has one entry per input image, in the same order.

    Each image is read in its own call on purpose. The model pads every image in a batch to
    the width of the widest one, so batching a short speaker name together with a long spoken
    line made reading the name as slow as reading the line (measured: 132 ms batched against
    51 ms as two separate calls).
    """
    if not lines:
        return []

    load(language)
    readings: list[Recognised] = []
    with predict_lock:
        engine = create_engine(get_ocr_model(language))
        for line in lines:
            # The model expects a 3-channel image; our masks are single-channel black and white.
            image = cv2.cvtColor(line, cv2.COLOR_GRAY2BGR) if line.ndim == 2 else line
            result = engine.predict(image)[0]
            readings.append(Recognised(text=result["rec_text"], score=float(result["rec_score"])))
    return readings
