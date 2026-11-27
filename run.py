#!/usr/bin/env python3
"""Genshin Dialogue Translator.

    uv run python run.py                   # HUD + live capture
    uv run python run.py --demo            # HUD with sample dialogue, no capture
    uv run python run.py --print-size      # where the HUD would dock
    uv run python run.py --check-capture   # why capture fails; which app to allow
"""

from src.app import main

if __name__ == "__main__":
    raise SystemExit(main())
