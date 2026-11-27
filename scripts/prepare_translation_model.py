"""Prepare Opus-MT translation pairs for the HUD.

    uv run --no-dev --group models python scripts/prepare_translation_model.py
    uv run --no-dev --group models python scripts/prepare_translation_model.py --pair en-zh
    uv run --no-dev --group models python scripts/prepare_translation_model.py --pair zh-en
    uv run --no-dev --group models python scripts/prepare_translation_model.py --pair ja-en

It downloads the Helsinki-NLP model from Hugging Face, converts it to CTranslate2 INT8, and
saves the tokenizer next to it under the app data folder. Most common English/Chinese routes
download a preconverted, checksum-verified pack in the app; use this script for a route that is
not present in that catalog, or to rebuild a local pair.

Needs the optional `models` dependency group (torch) for conversion. The running app loads the
converted files with CTranslate2 alone and never downloads a pair during gameplay.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.services.translation.pairs import HF_MODELS, PAIRS_DIR, prepare_pair  # noqa: E402

DEFAULT_PAIRS = ("en-zh", "zh-en")


def check(pair: str, root: Path) -> None:
    """Load the pair exactly as the app does and try a short translation."""
    from src.services.translation.service import TranslationService
    from src.services.translation.config import TranslationConfig

    print(f"Checking pair {pair}...")
    service = TranslationService(config=TranslationConfig(pairs_dir=root))
    if pair == "en-zh":
        answer = service.translate_detailed("Welcome to Mondstadt, Traveler!", "en")
        print(f"  en -> zh: {answer.text}")
        if answer.error or not answer.text.strip():
            raise RuntimeError(answer.error or "the converted model returned an empty translation")
    elif pair == "zh-en":
        answer = service.translate_detailed(
            "欢迎来到蒙德，旅行者！", "zh-Hans", target_language="en"
        )
        print(f"  zh -> en: {answer.text}")
        if answer.error or not answer.text.strip():
            raise RuntimeError(answer.error or "the converted model returned an empty translation")
    else:
        # Just prove the pair loads.
        service.load_pair(pair)
        print(f"  {pair} loaded")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare an Opus-MT (Marian) translation pair.")
    parser.add_argument(
        "--pair",
        default=None,
        choices=sorted(HF_MODELS),
        help="prepare only this language pair (default: en-zh and zh-en)",
    )
    parser.add_argument("--output-dir", type=Path, default=PAIRS_DIR, help=f"default: {PAIRS_DIR}")
    parser.add_argument("--quantization", default="int8", help="CTranslate2 quantization (default: int8)")
    parser.add_argument("--force", action="store_true", help="convert again even if a valid pair exists")
    args = parser.parse_args()

    pairs = (args.pair,) if args.pair else DEFAULT_PAIRS
    for pair in pairs:
        prepare_pair(pair, root=args.output_dir, quantization=args.quantization, force=args.force)
        check(pair, args.output_dir)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
