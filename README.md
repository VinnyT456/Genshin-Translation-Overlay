# Genshin Dialogue Translator

I built this because I wanted to understand more of Genshin’s dialogue while I play, without
having to keep switching between the game and a dictionary. The small HUD reads the dialogue,
shows the translation above the original, and keeps pinyin, vocabulary, and grammar close by.

It works on macOS and Windows. Chinese is the main learning focus, but the game text can be read
in several languages and translated to English or Chinese.

## A quick look

The redacted demo plays inline below. The player UID is blurred throughout.

https://github.com/user-attachments/assets/d2513984-2096-44ae-a022-2edb824c9663

[Download the redacted demo](docs/media/demo.mp4)

<details>
<summary>More screenshots</summary>

**Vocabulary:**

![Vocabulary page for an English translation](docs/images/vocabulary-english-target.png)

**Breakdown:**

![Breakdown page for an English translation](docs/images/breakdown-english-target.png)

**Settings:**

![Learning settings](docs/images/settings-learning.png)

</details>

## Getting started

Install [uv](https://docs.astral.sh/uv/), then start the app:

```bash
uv run --no-dev python run.py
```

Model weights are kept outside the installer and saved locally on your device. On first launch, the
OCR reader and text detector are downloaded as needed; the HUD shows their loading progress. Open
Settings → Languages → Offline models and choose **Download selected models** to prepare the voice
and translation models before you need them. If you skip that step, those models download the first
time you use translation or pronunciation. Later launches reuse downloaded files.

The app downloads only the translation route it needs. English↔Chinese model packs can be
downloaded directly by the app; other source languages can use an English bridge where a matching
model pack exists.

If a model download is interrupted, the app retries when that feature is needed again. Translation
text stays on your computer; the app does not send game dialogue to a translation service.

You can start with `uv run --no-dev python run.py --demo` to explore the HUD without opening the
game. For a translation route that is not in the automatic model catalog, prepare it manually with
`uv run --no-dev --group models python scripts/prepare_translation_model.py --pair <pair>`.

## How to use

1. Start Genshin Impact in windowed or borderless mode, then open the translator. On macOS, grant
   Screen Recording access to the app or terminal you launched it from, then restart that launcher.
2. Wait for the OCR progress bar to finish and the HUD to show **Live**. The first OCR setup can
   take a little while because its reader and text detector are downloaded on first use. The
   selected game-text language controls which OCR reader is loaded.
3. Use the language selectors in the HUD to choose the game’s text language and whether you want
   the translation in English or Chinese. Translation begins when the dialogue is read and its
   text settles. Chinese output includes pinyin when that learning aid is enabled.
4. Click a word or its pinyin to hear that word. Use **Listen** for the full line, and open
   **Vocabulary** or **Breakdown** for definitions and grammar notes. Speech is generated locally.
5. Open **Settings → Languages → Offline models** and select **Download selected models** to
   prepare the selected translation and voice models. Use the other settings pages to adjust OCR
   confidence, pinyin, vocabulary help, grammar notes, and voice. If capture is not working, run
   `uv run python run.py --check-capture` for a diagnostic.

The HUD follows the game window. On Windows, hold **Alt** to temporarily use the HUD when
click-through is on; on macOS, hold **Option**.

### On macOS

Allow Screen Recording for the app that launches Python (such as Terminal or Cursor), then restart
it. If capture is not working, run `uv run python run.py --check-capture` for a diagnostic.

### On Windows

Run `uv run --no-dev python run.py`. Capture uses Windows Graphics Capture and does not
show a screen-recording permission prompt. Windows 10 version 1903 or newer is required. Windowed
or borderless fullscreen mode is the best place to start; exclusive fullscreen overlays can vary
by graphics driver. If the game is not found, try `uv run python run.py --check-capture`.

The Windows path is new and still needs more testing on real Windows gaming setups. The capture
code targets Genshin’s window directly, and the HUD, OCR, translation, and learning pages are shared
with macOS.

## What’s in the HUD

- **Dialogue:** translation first, original game text below. Chinese translations include pinyin.
- **Vocabulary:** tap a known word to see its meaning and save it to the journal.
- **Breakdown:** review the sentence, pinyin, word meanings, and grammar notes.
- **Pronunciation:** click a word’s pinyin or use Listen for a full line. Voice models run locally.
- **Settings:** choose the game’s text language, English or Chinese output, OCR confidence, voice,
  HUD appearance, and learning aids.
- **Journal:** revisit saved words and flashcards from past dialogue.

## Translation models

The default translation engine is Helsinki-NLP Opus-MT, run locally with CTranslate2. The app
downloads the selected CTranslate2 pack on first use, checks its SHA-256, and saves it in your
application data folder. Other routes can be prepared manually with PyTorch once, then run locally
with CTranslate2. For example:

```bash
uv run --no-dev --group models python scripts/prepare_translation_model.py --pair zh-en
uv run --no-dev --group models python scripts/prepare_translation_model.py --pair en-zh
```

Models are stored in your application data folder. Other supported game languages can use the
available English and Chinese model routes. The optional llama.cpp backend is available with
`uv sync --extra llama` and a compatible GGUF model.

## Downloadable builds

Pushing to `main` builds a macOS `.dmg` and a Windows `.exe` as GitHub Actions artifacts. Pushing a
version tag such as `v0.2.0` also attaches both files to a GitHub Release. Running the workflow
manually makes them available as artifacts too. These builds are currently unsigned, so macOS or
Windows may show a security prompt the first time you open one.

Translation and speech weights are not bundled with the installers; the app downloads them after
launch and keeps them in the per-user data folder. This keeps the installers smaller.

## Thanks

This project was inspired by [TeyvatTranslator](https://github.com/kaseyho/TeyvatTranslator),
another project about learning Chinese through Genshin Impact. Thanks to Kasey Ho for showing what
this kind of game companion could look like.

This app also builds on work from:

- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) for text detection and recognition.
- [PaddleX](https://github.com/PaddlePaddle/PaddleX), [ONNX Runtime](https://github.com/microsoft/onnxruntime),
  and [OpenCV](https://github.com/opencv/opencv) for OCR inference and image processing.
- [windows-capture](https://github.com/NiiightmareXD/windows-capture) and
  [Windows Graphics Capture](https://learn.microsoft.com/windows/uwp/audio-video-camera/screen-capture)
  for Windows game-window capture.
- [CTranslate2](https://github.com/OpenNMT/CTranslate2) and
  [Helsinki-NLP Opus-MT](https://github.com/Helsinki-NLP/Opus-MT), with Hugging Face
  [Transformers](https://github.com/huggingface/transformers) and
  [SentencePiece](https://github.com/google/sentencepiece), for local translation.
- [Unbakedcookie's converted OPUS-MT packs](https://huggingface.co/Unbakedcookie/live-translator-models)
  for first-run CTranslate2 downloads. Each pack keeps the upstream model's license and attribution.
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) for local speech generation.
- [pypinyin](https://github.com/mozillazg/python-pinyin) and
  [OpenCC](https://github.com/yichen0831/opencc-python) for Chinese learning support.
- [PyQt](https://riverbankcomputing.com/software/pyqt/) and
  [PyObjC](https://github.com/ronaldoussoren/pyobjc) for the desktop interface and macOS APIs;
  [PyInstaller](https://github.com/pyinstaller/pyinstaller) for packaged builds.
- [uv](https://github.com/astral-sh/uv) for Python environment and dependency management.

## License

The project’s original code is available under the MIT License; see [LICENSE](LICENSE). That
license does not grant rights to Genshin Impact content or trademarks, game-derived terminology
data, screenshots or demo video, or third-party libraries and model weights. Those remain subject
to their respective owners’ rights and terms.

## Disclaimer

This is an unofficial fan project. It is **not affiliated with, endorsed by, or sponsored by
HoYoverse or Cognosphere**. Use it at your own risk. The project maintainers are not responsible
for anything that happens while you use it, including game or account issues, lost data, or damage
to your device.
