"""Translation with the real downloaded model. Slow, and skipped when the model is not prepared.

    uv run python scripts/prepare_translation_model.py     # once
    uv run pytest -m slow tests/test_translation_model.py
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.services.translation.pairs import pair_dir  # noqa: E402
from src.services.translation.service import TranslationService  # noqa: E402

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        pair_dir("en-zh").problem() is not None,
        reason="the en-zh translation pair has not been prepared",
    ),
]


@pytest.fixture(scope="module")
def service():
    return TranslationService()


def has_chinese(text):
    return any("\u4e00" <= character <= "\u9fff" for character in text)


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Welcome to Mondstadt, Traveler!"),
        ("ja", "旅人、モンドへようこそ！"),
        ("ko", "여행자님, 몬드에 오신 것을 환영합니다!"),
        ("ru", "Добро пожаловать в Мондштадт, путешественник!"),
        ("fr", "Bienvenue à Mondstadt, voyageur !"),
        ("de", "Willkommen in Mondstadt, Reisender!"),
        ("es", "¡Bienvenido a Mondstadt, viajero!"),
        ("pt", "Bem-vindo a Mondstadt, viajante!"),
        ("th", "ยินดีต้อนรับสู่มอนด์สตัดท์ นักเดินทาง!"),
        ("id", "Selamat datang di Mondstadt, Traveler!"),
        ("vi", "Chào mừng đến Mondstadt, Nhà Lữ Hành!"),
        ("tr", "Mondstadt'a hoş geldin, Gezgin!"),
    ],
)
def test_every_language_translates_into_chinese(service, language, text):
    result = service.translate_detailed(text, language)
    assert result.ok and has_chinese(result.text)
    assert "__" not in result.text and "</s>" not in result.text  # no leftover special tokens


def test_traditional_output(service):
    simplified = service.translate("Welcome to Mondstadt, Traveler!", "en")
    traditional = service.translate("Welcome to Mondstadt, Traveler!", "en", traditional_chinese=True)
    assert simplified != traditional and "欢迎" in simplified and "歡迎" in traditional


def test_long_dialogue_is_not_cut_short(service):
    # 60 sentences: far beyond the model's input limit, so the text has to be split.
    text = " ".join(f"Sentence number {i} is here." for i in range(60))
    result = service.translate(text, "en")
    assert len(result) > 300  # every sentence produced some Chinese


def test_the_real_model_runs_without_pytorch():
    # A fresh interpreter, because other tests in the same session may have imported torch.
    code = (
        "import sys\n"
        "from src.services.translation.service import TranslationService\n"
        "s = TranslationService()\n"
        "assert s.translate('Hello, Traveler!', 'en')\n"
        "assert 'torch' not in sys.modules, 'torch was imported'\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stderr[-800:]


def test_repeat_is_served_from_the_cache(service):
    service.translate("Good morning, Traveler!", "en")
    assert service.translate_detailed("Good morning, Traveler!", "en").cached
