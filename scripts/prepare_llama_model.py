#!/usr/bin/env python3
"""Download a Gemma 4 E2B GGUF for llama.cpp translation.

Example:
    uv run python scripts/prepare_llama_model.py
    uv run python scripts/prepare_llama_model.py --quant Q8_0
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from src.paths import DEFAULT_LLAMA_MODEL, LLAMA_MODELS_DIR

HF_REPO = "ggml-org/gemma-4-E2B-it-GGUF"
DEFAULT_QUANT = "Q4_K_M"


def main() -> int:
    parser = argparse.ArgumentParser(description="Download Gemma 4 E2B GGUF for translation")
    parser.add_argument(
        "--quant",
        default=DEFAULT_QUANT,
        help=f"Hugging Face file variant (default {DEFAULT_QUANT})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_LLAMA_MODEL,
        help="Where to save the GGUF",
    )
    args = parser.parse_args()
    LLAMA_MODELS_DIR.mkdir(parents=True, exist_ok=True)
    dest = args.out
    if dest.is_file():
        print(f"Already present: {dest}")
        return 0
    hf = shutil.which("huggingface-cli") or shutil.which("hf")
    if hf is None:
        print(
            "Install the Hugging Face CLI (pip install huggingface-hub), then run:\n"
            f"  hf download {HF_REPO} --include '*{args.quant}*' --local-dir {LLAMA_MODELS_DIR}",
            file=sys.stderr,
        )
        return 1
    cmd = [
        hf,
        "download",
        HF_REPO,
        "--include",
        f"*{args.quant}*",
        "--local-dir",
        str(LLAMA_MODELS_DIR),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    ggufs = sorted(LLAMA_MODELS_DIR.glob(f"*{args.quant}*.gguf"))
    if not ggufs:
        print(f"No GGUF matching {args.quant} in {LLAMA_MODELS_DIR}", file=sys.stderr)
        return 1
    chosen = ggufs[0]
    if chosen != dest:
        shutil.copy2(chosen, dest)
    print(f"Ready: {dest}")
    print("Settings > Languages > Translation engine > llama.cpp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())