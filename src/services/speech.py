"""Speak dialogue with language-matched local voices (sherpa-onnx).

Used for pronunciation practice: the Listen buttons in the HUD, the dictionary popup and the
journal all call `Speech.speak(text)`. Nothing is sent over the internet while speaking.

How it works:
    1. Chinese uses the small AISHELL-3 voice; English and other supported languages use the
       multilingual Supertonic voice. Thai uses a matching macOS voice if one is installed.
    2. The voice style follows a known dialogue speaker's gender when possible. Settings can
       force a female or male voice for names the app does not recognize.
    3. The text is turned into a WAV file by the model. Finished audio is cached on disk, so
       hearing the same word or line again is instant.
    4. The WAV file is played with the platform audio player (`afplay` on macOS, `winsound` on Windows).

All of that happens on a background thread. `Speech` tells the interface what it is doing
through the `state_changed` signal, so a button can show "downloading" or "playing".
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import wave
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal

from src.capture.languages import normalise
from src.log import log
from src.paths import DATA_DIR

MODELS_DIR = DATA_DIR / "models"
SUPERTONIC_NAME = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
SUPERTONIC_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{SUPERTONIC_NAME}.tar.bz2"
SUPERTONIC_DIR = MODELS_DIR / SUPERTONIC_NAME
AISHELL3_NAME = "vits-icefall-zh-aishell3"
AISHELL3_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{AISHELL3_NAME}.tar.bz2"
AISHELL3_DIR = MODELS_DIR / AISHELL3_NAME
AUDIO_CACHE_DIR = DATA_DIR / "speech"
_MODEL_DOWNLOAD_LOCKS: dict[str, threading.Lock] = {}
_MODEL_DOWNLOAD_LOCKS_GUARD = threading.Lock()

# Files that must exist for the model to be usable.
SUPERTONIC_FILES = (
    "duration_predictor.int8.onnx",
    "text_encoder.int8.onnx",
    "vector_estimator.int8.onnx",
    "vocoder.int8.onnx",
    "tts.json",
    "unicode_indexer.bin",
    "voice.bin",
)
AISHELL3_FILES = (
    "model.onnx",
    "lexicon.txt",
    "tokens.txt",
    "phone.fst",
    "date.fst",
    "number.fst",
)
SUPERTONIC_LANGUAGES = frozenset(
    {"de", "en", "es", "fr", "id", "ja", "ko", "pt", "ru", "tr", "vi"}
)

# Speaking speed: 1.0 is the model's natural pace. Learners understand a little slower
# speech better, and single words sound rushed at the normal pace. Settings > Learning
# stores a percent (default 90); these constants are the fallbacks when no setting is passed.
SENTENCE_SPEED = 0.9
WORD_SPEED = 0.8


def speed_from_percent(percent: int) -> float:
    """Turn the settings slider (50–150) into the model's speed argument."""
    return max(0.5, min(1.5, percent / 100))


def word_speed_from_percent(percent: int) -> float:
    """Single words a touch slower than the sentence pace so each syllable is clear."""
    return max(0.5, speed_from_percent(percent) * 0.9)

# What `Speech.state_changed` reports.
IDLE = "idle"
DOWNLOADING = "downloading"  # detail: percent done, "0".."100"
GENERATING = "generating"  # the model is turning text into audio
PLAYING = "playing"
FAILED = "failed"  # detail: what went wrong


def model_ready(language: str = "zh-Hans") -> bool:
    """True when the matching local voice model is present and complete."""
    language = normalise(language)
    if language in {"zh-Hans", "zh-Hant"}:
        return all((AISHELL3_DIR / name).is_file() for name in AISHELL3_FILES)
    if language in SUPERTONIC_LANGUAGES:
        return all((SUPERTONIC_DIR / name).is_file() for name in SUPERTONIC_FILES)
    return False


def supports_language(language: str) -> bool:
    """Whether the app has a voice backend for this output language."""
    language = normalise(language)
    if language in {"zh-Hans", "zh-Hant"} or language in SUPERTONIC_LANGUAGES:
        return True
    return language == "th" and Speech.system_voice_for(language) is not None


def _download_lock(language: str) -> threading.Lock:
    model_key = "zh" if normalise(language) in {"zh-Hans", "zh-Hant"} else "multilingual"
    with _MODEL_DOWNLOAD_LOCKS_GUARD:
        return _MODEL_DOWNLOAD_LOCKS.setdefault(model_key, threading.Lock())


def download_model(progress: Callable[[int], None], language: str = "zh-Hans") -> None:
    """Download the matching model once, even if startup and Listen request it together."""
    language = normalise(language)
    with _download_lock(language):
        if model_ready(language):
            progress(100)
            return
        _download_model(progress, language)


def _download_model(progress: Callable[[int], None], language: str) -> None:
    """Download and atomically install one voice model. `progress` receives 0..100."""
    language = normalise(language)
    if language in {"zh-Hans", "zh-Hant"}:
        name, url, destination, required = AISHELL3_NAME, AISHELL3_URL, AISHELL3_DIR, AISHELL3_FILES
    elif language in SUPERTONIC_LANGUAGES:
        name, url, destination, required = SUPERTONIC_NAME, SUPERTONIC_URL, SUPERTONIC_DIR, SUPERTONIC_FILES
    else:
        raise RuntimeError(f"No downloadable speech model supports {language!r}.")
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=MODELS_DIR) as scratch:
        archive = Path(scratch) / "model.tar.bz2"
        with urllib.request.urlopen(url, timeout=30) as response, open(archive, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while chunk := response.read(1024 * 256):
                out.write(chunk)
                done += len(chunk)
                if total:
                    progress(min(99, done * 100 // total))

        # Unpack into the scratch folder first, then move into place, so a crash halfway
        # never leaves a model folder that looks complete but is not.
        with tarfile.open(archive, "r:bz2") as tar:
            tar.extractall(scratch, filter="data")
        unpacked = next(
            (candidate for candidate in Path(scratch).rglob(required[0]) if candidate.is_file()),
            None,
        )
        if unpacked is None:
            raise RuntimeError(f"The downloaded {name} archive is missing {required[0]}.")
        unpacked_dir = unpacked.parent
        missing = [file for file in required if not (unpacked_dir / file).is_file()]
        if missing:
            raise RuntimeError(f"The downloaded {name} archive is missing {', '.join(missing)}.")
        staging = MODELS_DIR / f".{name}.staging"
        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(unpacked_dir, staging)
        if destination.exists():
            shutil.rmtree(destination)
        shutil.move(str(staging), str(destination))
    progress(100)


def prefetch_model_async(
    language: str,
    on_done: Callable[[str | None], None] | None = None,
) -> threading.Thread | None:
    """Prepare the selected voice in the background; optionally report an error to the UI."""
    language = normalise(language)
    if language == "th" or language not in {"zh-Hans", "zh-Hant", *SUPERTONIC_LANGUAGES}:
        if on_done:
            on_done(None)
        return None
    if model_ready(language):
        if on_done:
            on_done(None)
        return None

    def warm() -> None:
        try:
            model_label = "Chinese" if language in {"zh-Hans", "zh-Hant"} else "multilingual"
            log("speech", f"Preparing the {model_label} voice model in the background...")
            download_model(lambda _percent: None, language)
            log("speech", "Voice model ready.")
            if on_done:
                on_done(None)
        except Exception as error:
            # TTS remains optional; a later Listen action retries the same safe download path.
            log("speech", f"Voice model will download when pronunciation is requested: {error}")
            if on_done:
                on_done(str(error))

    thread = threading.Thread(target=warm, name=f"speech-model-{language}", daemon=True)
    thread.start()
    return thread


@lru_cache(maxsize=2)
def create_engine(model_kind: str = "supertonic"):
    """Load one sherpa voice engine. Chinese uses AISHELL-3; other locales use Supertonic."""
    # Imported here because sherpa-onnx is only needed once someone asks to hear something.
    import sherpa_onnx

    if model_kind == "supertonic":
        model = sherpa_onnx.OfflineTtsModelConfig(
            supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(
                duration_predictor=str(SUPERTONIC_DIR / SUPERTONIC_FILES[0]),
                text_encoder=str(SUPERTONIC_DIR / SUPERTONIC_FILES[1]),
                vector_estimator=str(SUPERTONIC_DIR / SUPERTONIC_FILES[2]),
                vocoder=str(SUPERTONIC_DIR / SUPERTONIC_FILES[3]),
                tts_json=str(SUPERTONIC_DIR / SUPERTONIC_FILES[4]),
                unicode_indexer=str(SUPERTONIC_DIR / SUPERTONIC_FILES[5]),
                voice_style=str(SUPERTONIC_DIR / SUPERTONIC_FILES[6]),
            ),
            num_threads=2,
            provider="cpu",
        )
        config = sherpa_onnx.OfflineTtsConfig(model=model)
    elif model_kind == "aishell3":
        model = sherpa_onnx.OfflineTtsModelConfig(
            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=str(AISHELL3_DIR / "model.onnx"),
                lexicon=str(AISHELL3_DIR / "lexicon.txt"),
                tokens=str(AISHELL3_DIR / "tokens.txt"),
            ),
            num_threads=2,
            provider="cpu",
        )
        config = sherpa_onnx.OfflineTtsConfig(
            model=model,
            rule_fsts=",".join(str(AISHELL3_DIR / name) for name in ("phone.fst", "date.fst", "number.fst")),
        )
    else:
        raise ValueError(f"Unknown speech model kind: {model_kind}")
    return sherpa_onnx.OfflineTts(config)


def speakable(text: str) -> str:
    """Clean up OCR text for the voice: no stray spaces, and "……" becomes a pause."""
    return " ".join(text.replace("……", "，").replace("...", "，").replace("~", "").split())


def cache_path(
    text: str, speed: float, language: str = "zh-Hans", gender: str = "female"
) -> Path:
    """Where the audio for `text` at `speed` is (or will be) stored."""
    language = normalise(language)
    model = "macos-thai" if language == "th" else "aishell3" if language in {"zh-Hans", "zh-Hant"} else "supertonic"
    sid = voice_sid(language, gender)
    key = hashlib.sha1(f"{model}|{language}|{sid}|{speed}|{text}".encode()).hexdigest()
    suffix = ".aiff" if language == "th" else ".wav"
    return AUDIO_CACHE_DIR / f"{key}{suffix}"


def infer_speaker_gender(speaker: str) -> str | None:
    """Return a best-effort gender for well-known Genshin speakers, or None."""
    cleaned = "".join(character for character in speaker.casefold() if character.isalnum())
    if not cleaned:
        return None
    female_names = {
        "paimon", "lumine", "amber", "安柏", "lisa", "丽莎", "jean", "琴", "barbara", "芭芭拉",
        "noelle", "诺艾尔", "fischl", "菲谢尔", "sucrose", "砂糖", "mona", "莫娜", "klee", "可莉",
        "diona", "迪奥娜", "eula", "优菈", "xiangling", "香菱", "beidou", "北斗", "ningguang", "凝光",
        "keqing", "刻晴", "qiqi", "七七", "ganyu", "甘雨", "hutao", "胡桃", "yanfei", "烟绯",
        "yunjin", "云堇", "shenhe", "申鹤", "yelan", "夜兰", "yaoyao", "瑶瑶", "xinyan", "辛焱",
        "yaemiko", "八重神子", "kokomi", "珊瑚宫心海", "ayaka", "神里绫华", "yoimiya", "宵宫",
        "sayu", "早柚", "kukishinobu", "久岐忍", "kirara", "绮良良", "layla", "莱依拉", "faruzan", "法露珊",
        "candace", "坎蒂丝", "dehya", "迪希雅", "nilou", "妮露", "nahida", "纳西妲", "collei", "柯莱",
        "lynette", "琳妮特", "navia", "娜维娅", "clorinde", "克洛琳德", "furina", "芙宁娜",
        "charlotte", "夏洛蒂", "sigewinne", "希格雯", "chiori", "千织", "emilie", "艾梅莉埃",
        "xianyun", "闲云", "mualani", "玛拉妮", "xilonen", "希诺宁", "citlali", "茜特菈莉",
    }
    male_names = {
        "aether", "空", "albedo", "阿贝多", "kaeya", "凯亚", "diluc", "迪卢克", "venti", "温迪",
        "razor", "雷泽", "bennett", "班尼特", "chongyun", "重云", "xingqiu", "行秋", "zhongli", "钟离",
        "xiao", "魈", "tartaglia", "childe", "达达利亚", "thoma", "托马", "kazuha", "枫原万叶",
        "gorou", "五郎", "aratakiitto", "荒泷一斗", "ayato", "神里绫人", "heizou", "鹿野院平藏",
        "tighnari", "提纳里", "cyno", "赛诺", "kaveh", "卡维", "wanderer", "scaramouche", "流浪者",
        "lyney", "林尼", "freminet", "菲米尼", "wriothesley", "莱欧斯利", "neuvillette", "那维莱特",
        "gaming", "嘉明", "sethos", "赛索斯", "kinich", "基尼奇", "ororon", "欧洛伦", "timaeus", "蒂玛乌斯",
    }
    if cleaned in female_names:
        return "female"
    if cleaned in male_names:
        return "male"
    return None


def resolve_voice_gender(speaker: str, preference: str = "auto") -> str:
    """Match known character names; use a predictable default for unknown NPC names."""
    if preference in {"female", "male"}:
        return preference
    return infer_speaker_gender(speaker) or "female"


def voice_sid(language: str, gender: str) -> int:
    """Choose a female or male preset for the selected language family."""
    if language in {"zh-Hans", "zh-Hant"}:
        # AISHELL-3's documented examples identify SID 10 as Liliana and SID 21 as Liubei.
        return 10 if gender != "male" else 21
    return 0 if gender != "male" else 5


def write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    """Save mono float samples (-1..1) as a 16-bit WAV file, written atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    partial = path.with_suffix(".part")
    with wave.open(str(partial), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())
    partial.replace(path)


@lru_cache(maxsize=1)
def traditional_to_simplified():
    """AISHELL-3 reads Simplified Chinese; convert Traditional lines before synthesis."""
    from opencc import OpenCC

    return OpenCC("t2s")


class Speech(QObject):
    """Speaks text on a background thread and reports progress through a signal."""

    # (state, detail): see IDLE, DOWNLOADING, GENERATING, PLAYING and FAILED above.
    state_changed = pyqtSignal(str, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = IDLE
        # Every call to `speak` gets a new number. A request that is no longer the newest
        # stops quietly, so clicking Listen twice never plays two voices over each other.
        self.request = 0
        self.player: subprocess.Popen | None = None
        self.engine_lock = threading.Lock()  # the model runs one text at a time
        self._speech_context = threading.local()

    # ----- called from the interface (main thread) -----

    def is_active(self) -> bool:
        """True while something is being prepared or played."""
        return self.state != IDLE and self.state != FAILED

    def speak(
        self,
        text: str,
        speed: float = SENTENCE_SPEED,
        language: str = "zh-Hans",
        speaker_name: str = "",
        voice_gender: str = "auto",
    ) -> None:
        """Say `text`. Any speech that is already going on is stopped first."""
        text = speakable(text)
        if not text:
            return
        language = normalise(language)
        voice_gender = resolve_voice_gender(speaker_name, voice_gender)
        self.stop()
        self.request += 1
        threading.Thread(
            target=self.run,
            args=(self.request, text, speed, language, voice_gender),
            name="speech",
            daemon=True,
        ).start()

    def stop(self) -> None:
        """Cancel the current request and silence the player."""
        self.request += 1  # makes the running thread give up
        if sys.platform == "win32":
            try:
                import winsound

                winsound.PlaySound(None, 0)
            except RuntimeError:
                pass
        else:
            player = self.player
            if player is not None and player.poll() is None:
                player.terminate()
        self.set_state(IDLE)

    # ----- the background thread -----

    def run(
        self,
        request: int,
        text: str,
        speed: float,
        language: str = "zh-Hans",
        gender: str = "female",
    ) -> None:
        try:
            self._speech_context.language = normalise(language)
            self._speech_context.gender = gender
            path = cache_path(text, speed, language, gender)
            if not path.exists():
                self.ensure_model(request)
                if request != self.request:
                    return
                self.set_state(GENERATING)
                self.generate(path, text, speed)
            if request != self.request:
                return
            self.play(request, path)
        except Exception as error:  # network down, disk full, model damaged...
            log("speech", f"error: {error}")
            if request == self.request:
                self.set_state(FAILED, str(error))

    def ensure_model(self, request: int, language: str | None = None) -> None:
        """Download the matching local voice model on its first use."""
        language = normalise(language or getattr(self._speech_context, "language", "zh-Hans"))
        if language == "th":
            if self.system_voice_for(language) is None:
                raise RuntimeError("Install a Thai voice in macOS Settings → Accessibility → Read & Speak.")
            return
        if model_ready(language):
            return

        def report(percent: int) -> None:
            if request == self.request:
                self.set_state(DOWNLOADING, str(percent))

        model_label = "Chinese" if language in {"zh-Hans", "zh-Hant"} else "multilingual"
        log("speech", f"Downloading the {model_label} voice model (once)...")
        self.set_state(DOWNLOADING, "0")
        download_model(report, language)
        log("speech", "Voice model ready.")

    @staticmethod
    @lru_cache(maxsize=16)
    def system_voice_for(language: str) -> str | None:
        """Return an installed macOS voice whose locale matches `language`, if any."""
        if sys.platform != "darwin":
            return None
        try:
            output = subprocess.run(
                ["say", "-v", "?"], capture_output=True, text=True, check=False
            ).stdout
        except OSError:
            return None
        for line in output.splitlines():
            before_comment = line.split("#", 1)[0].strip().split()
            if len(before_comment) < 2:
                continue
            locale = before_comment[-1].replace("-", "_").split("_", 1)[0].lower()
            if locale == language.lower():
                return " ".join(before_comment[:-1])
        return None

    def generate(self, path: Path, text: str, speed: float, language: str = "zh-Hans") -> None:
        """Turn `text` into audio at `path` using its matching language voice."""
        language = normalise(getattr(self._speech_context, "language", language))
        gender = getattr(self._speech_context, "gender", "female")
        if language == "th":
            voice = self.system_voice_for(language)
            if not voice:
                raise RuntimeError("No Thai macOS voice is installed.")
            rate = str(max(80, min(400, round(175 * speed))))
            subprocess.run(
                ["say", "-v", voice, "-r", rate, "-o", str(path), text],
                check=True,
                capture_output=True,
            )
            return

        with self.engine_lock:
            sid = voice_sid(language, gender)
            if language in {"zh-Hans", "zh-Hant"}:
                if language == "zh-Hant":
                    text = traditional_to_simplified().convert(text)
                audio = create_engine("aishell3").generate(text, sid=sid, speed=speed)
            else:
                import sherpa_onnx

                generation = sherpa_onnx.GenerationConfig()
                generation.sid = sid
                generation.num_steps = 8
                generation.speed = speed
                generation.extra["lang"] = language
                audio = create_engine("supertonic").generate(text, generation)
        write_wav(path, np.array(audio.samples, dtype=np.float32), audio.sample_rate)

    def play(self, request: int, path: Path) -> None:
        """Play a WAV file and wait until it ends (or is stopped)."""
        self.set_state(PLAYING)
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            with wave.open(str(path), "rb") as audio_file:
                seconds = audio_file.getnframes() / audio_file.getframerate()
            deadline = time.monotonic() + seconds
            while request == self.request and time.monotonic() < deadline:
                time.sleep(0.02)
        else:
            self.player = subprocess.Popen(["afplay", str(path)])
            self.player.wait()
        if request == self.request:  # finished by itself, not cut off by a newer request
            self.set_state(IDLE)

    def set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self.state_changed.emit(state, detail)  # Qt delivers this on the main thread
