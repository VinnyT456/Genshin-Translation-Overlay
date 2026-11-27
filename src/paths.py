"""Filesystem locations shared across the package.

All paths are absolute, so they work no matter which directory the app is launched from.
"""

import os
from pathlib import Path

# Repo root (parent of `src/`). Bundled data and assets live here.
REPO_ROOT = Path(__file__).resolve().parents[1]

APP_DATA_NAME = "GenshinDialogueTranslator"
if os.name == "nt":
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    CACHE_DIR = local_app_data / APP_DATA_NAME / "Cache"
    DATA_DIR = local_app_data / APP_DATA_NAME
else:
    # macOS caches are safe to delete; application support stores the journal and models.
    CACHE_DIR = Path.home() / "Library" / "Caches" / APP_DATA_NAME
    DATA_DIR = Path.home() / "Library" / "Application Support" / APP_DATA_NAME

# Bundled multilingual Genshin names (primary term glossary for translation).
BUNDLED_TERMS = REPO_ROOT / "data" / "genshin_terms.json"

# Wiki scrape cache + optional user term overrides (Application Support).
TERMS_DIR = DATA_DIR / "terms"

# Gemma 4 E2B GGUF for optional llama.cpp translation (Settings > Languages).
LLAMA_MODELS_DIR = DATA_DIR / "models" / "llama"
DEFAULT_LLAMA_MODEL = LLAMA_MODELS_DIR / "gemma-4-E2B-it-Q4_K_M.gguf"

# Static images shipped with the repo (icons painted at runtime live in CACHE_DIR).
ASSETS_DIR = REPO_ROOT / "assets"
