"""Build a platform-native app bundle for the GitHub release workflow."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "Genshin Dialogue Translator"


def main() -> int:
    from PyInstaller.__main__ import run

    packages = [
        "paddleocr",
        "paddlex",
        "onnxruntime",
        "cv2",
        "ctranslate2",
        "sentencepiece",
        "sacremoses",
        "jieba",
        "pypinyin",
        "opencc",
        "sherpa_onnx",
    ]
    if sys.platform == "win32":
        packages.append("windows_capture")

    arguments = [
        str(ROOT / "run.py"),
        "--noconfirm",
        "--clean",
        "--windowed",
        "--specpath",
        str(ROOT / "build" / "pyinstaller"),
        "--workpath",
        str(ROOT / "build" / "pyinstaller" / "work"),
        "--distpath",
        str(ROOT / "dist"),
        # PyTorch is only used by the optional model-conversion script. Runtime inference is
        # CTranslate2 + ONNX, so never bundle the large training stack if it happens to be
        # installed in a developer's environment.
        "--exclude-module",
        "torch",
        "--exclude-module",
        "torchvision",
        "--exclude-module",
        "torchaudio",
        # Only MarianTokenizer is used at runtime. Collecting every Transformers model family
        # adds hundreds of unused architectures and several minutes to each build.
        "--hidden-import",
        "transformers.models.marian.tokenization_marian",
        "--hidden-import",
        "transformers.models.marian.configuration_marian",
        "--name",
        APP_NAME,
        "--icon",
        str(ROOT / "assets" / ("app_icon.ico" if sys.platform == "win32" else "app_icon.icns")),
        "--add-data",
        f"{ROOT / 'data' / 'genshin_terms.json'}{os.pathsep}data",
    ]
    for package in packages:
        if importlib.util.find_spec(package) is not None:
            arguments.extend(("--collect-all", package))

    # macOS uses PyInstaller's .app output (onedir); Windows ships a single executable.
    if sys.platform == "win32":
        arguments.append("--onefile")

    run(arguments)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
