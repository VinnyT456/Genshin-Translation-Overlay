"""Opus-MT (Marian) language pairs on disk: download, convert, remember, forget.

Language routes use one or two bilingual models from Helsinki-NLP (CC-BY-4.0). Chinese remains
the default target. For other targets, routes pass through English when a matching pair exists.

Pairs live under the app data folder. The app loads pairs that have already been prepared:

    ~/Library/Application Support/GenshinDialogueTranslator/models/opus-mt/<pair>/

A small `usage.json` next to them records the last time each pair was loaded. Pairs that
sit unused for `UNUSED_AFTER_DAYS` are deleted so old languages do not keep eating disk.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import stat
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from src.log import log
from src.paths import DATA_DIR

PAIRS_DIR = DATA_DIR / "models" / "opus-mt"
USAGE_PATH = PAIRS_DIR / "usage.json"
UNUSED_AFTER_DAYS = 30

HF_MODELS: dict[str, str] = {
    "en-zh": "Helsinki-NLP/opus-mt-en-zh",
    "zh-en": "Helsinki-NLP/opus-mt-zh-en",
    "de-zh": "Helsinki-NLP/opus-mt-de-zh",
    "de-en": "Helsinki-NLP/opus-mt-de-en",
    "ja-en": "Helsinki-NLP/opus-mt-ja-en",
    "ko-en": "Helsinki-NLP/opus-mt-ko-en",
    "ru-en": "Helsinki-NLP/opus-mt-ru-en",
    "fr-en": "Helsinki-NLP/opus-mt-fr-en",
    "es-en": "Helsinki-NLP/opus-mt-es-en",
    "th-en": "Helsinki-NLP/opus-mt-th-en",
    "id-en": "Helsinki-NLP/opus-mt-id-en",
    "vi-en": "Helsinki-NLP/opus-mt-vi-en",
    "tr-en": "Helsinki-NLP/opus-mt-tr-en",
    "romance-en": "Helsinki-NLP/opus-mt-ROMANCE-en",
    "en-de": "Helsinki-NLP/opus-mt-en-de",
    "en-fr": "Helsinki-NLP/opus-mt-en-fr",
    "en-es": "Helsinki-NLP/opus-mt-en-es",
    "en-ru": "Helsinki-NLP/opus-mt-en-ru",
    "en-vi": "Helsinki-NLP/opus-mt-en-vi",
    "en-ja": "Helsinki-NLP/opus-mt-en-jap",
    "en-ko": "Helsinki-NLP/opus-mt-tc-big-en-ko",
    "en-pt": "Helsinki-NLP/opus-mt-tc-big-en-pt",
    "en-id": "Helsinki-NLP/opus-mt-en-id",
    "en-tr": "Helsinki-NLP/opus-mt-tc-big-en-tr",
}

MODEL_FILES = ("model.bin", "config.json")
PACK_REPOSITORY = "Unbakedcookie/live-translator-models"
PACK_REVISION = "50473df5681764ebdef107dd78f7d21da66c28a7"
PACK_MANIFEST_URL = (
    f"https://huggingface.co/{PACK_REPOSITORY}/resolve/{PACK_REVISION}/manifest.json"
)
PACK_FILE_URL = f"https://huggingface.co/{PACK_REPOSITORY}/resolve/{PACK_REVISION}/{{file}}"
PACK_DOWNLOAD_TIMEOUT = 60

_PAIR_LOCKS: dict[tuple[str, Path], threading.Lock] = {}
_PAIR_LOCKS_GUARD = threading.Lock()
_PACK_PAIR_ALIASES = {"pt-en": "romance-en"}
_CATALOG_LOCK = threading.Lock()
_CATALOG: dict[str, PreconvertedPack] | None = None
_CATALOG_LAST_FAILURE = 0.0
_CATALOG_RETRY_SECONDS = 30.0


@dataclass(frozen=True)
class PreconvertedPack:
    pair: str
    filename: str
    sha256: str
    byte_count: int
    upstream: str
    upstream_revision: str


def _read_preconverted_catalog() -> dict[str, PreconvertedPack]:
    """Read the pinned, checksum-listed CTranslate2 pack catalog."""
    request = urllib.request.Request(
        PACK_MANIFEST_URL,
        headers={"User-Agent": "GenshinDialogueTranslator/0.1"},
    )
    with urllib.request.urlopen(request, timeout=PACK_DOWNLOAD_TIMEOUT) as response:
        entries = json.loads(response.read().decode("utf-8"))

    catalog: dict[str, PreconvertedPack] = {}
    if not isinstance(entries, list):
        raise RuntimeError("The translation model catalog has an unexpected format.")
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        source, target = entry.get("src"), entry.get("tgt")
        if not isinstance(source, str) or not isinstance(target, str):
            continue
        pair = _PACK_PAIR_ALIASES.get(f"{source}-{target}", f"{source}-{target}")
        filename = entry.get("file")
        checksum = entry.get("sha256")
        upstream = entry.get("upstream")
        revision = entry.get("revision")
        size = entry.get("bytes")
        if (
            pair not in PAIR_ENDPOINTS
            or not isinstance(filename, str)
            or Path(filename).name != filename
            or not isinstance(checksum, str)
            or len(checksum) != 64
            or not isinstance(upstream, str)
            or not isinstance(revision, str)
            or not isinstance(size, int)
        ):
            continue
        catalog[pair] = PreconvertedPack(pair, filename, checksum, size, upstream, revision)
    return catalog


def preconverted_catalog() -> dict[str, PreconvertedPack]:
    """Cache the manifest; retry after a brief cooldown if the first request had no network."""
    global _CATALOG, _CATALOG_LAST_FAILURE
    if _CATALOG is not None:
        return _CATALOG
    with _CATALOG_LOCK:
        if _CATALOG is not None:
            return _CATALOG
        if time.monotonic() - _CATALOG_LAST_FAILURE < _CATALOG_RETRY_SECONDS:
            return {}
        try:
            _CATALOG = _read_preconverted_catalog()
            return _CATALOG
        except Exception as error:
            _CATALOG_LAST_FAILURE = time.monotonic()
            log("translation", f"Model catalog unavailable; the app will retry in the background: {error}")
            return {}


def _pair_lock(pair: str, root: Path) -> threading.Lock:
    key = (pair, root.resolve())
    with _PAIR_LOCKS_GUARD:
        return _PAIR_LOCKS.setdefault(key, threading.Lock())


def _download_verified_pack(pack: PreconvertedPack, destination: Path) -> None:
    request = urllib.request.Request(
        PACK_FILE_URL.format(file=pack.filename),
        headers={"User-Agent": "GenshinDialogueTranslator/0.1"},
    )
    digest = hashlib.sha256()
    byte_count = 0
    with urllib.request.urlopen(request, timeout=PACK_DOWNLOAD_TIMEOUT) as response, destination.open("wb") as output:
        while chunk := response.read(1024 * 1024):
            output.write(chunk)
            digest.update(chunk)
            byte_count += len(chunk)
    if byte_count != pack.byte_count:
        raise RuntimeError(
            f"Downloaded {pack.pair} model has {byte_count} bytes; expected {pack.byte_count}."
        )
    if digest.hexdigest() != pack.sha256:
        raise RuntimeError(f"Checksum verification failed for the {pack.pair} translation model.")


def _extract_model_archive(archive: Path, destination: Path) -> None:
    """Extract pack members without allowing paths to escape the staging directory."""
    destination.mkdir(parents=True, exist_ok=True)
    base = destination.resolve()
    with zipfile.ZipFile(archive) as zipped:
        for info in zipped.infolist():
            member = PurePosixPath(info.filename)
            if member.is_absolute() or ".." in member.parts:
                raise RuntimeError("The translation model archive contains an unsafe path.")
            target = (destination / Path(*member.parts)).resolve()
            if not target.is_relative_to(base):
                raise RuntimeError("The translation model archive contains an unsafe path.")
            file_type = (info.external_attr >> 16) & 0o170000
            if file_type == stat.S_IFLNK:
                raise RuntimeError("The translation model archive contains a symbolic link.")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipped.open(info) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)


def prepare_preconverted_pair(pair: str, root: Path = PAIRS_DIR) -> PairPaths:
    """Install a checksum-verified CTranslate2 pack without PyTorch conversion."""
    paths = pair_dir(pair, root)
    if paths.problem() is None:
        touch_usage(pair, USAGE_PATH if root == PAIRS_DIR else root / "usage.json")
        return paths

    try:
        pack = preconverted_catalog()[pair]
    except KeyError as error:
        raise RuntimeError(f"No preconverted download is available for {pair}.") from error

    with _pair_lock(pair, root):
        if paths.problem() is None:
            touch_usage(pair, USAGE_PATH if root == PAIRS_DIR else root / "usage.json")
            return paths
        root.mkdir(parents=True, exist_ok=True)
        log("translation", f"Downloading the {pair} translation model in the background...")
        with tempfile.TemporaryDirectory(dir=root, prefix=f".{pair}-download-") as scratch:
            scratch_path = Path(scratch)
            archive = scratch_path / pack.filename
            extracted = scratch_path / "extracted"
            staging = scratch_path / "prepared"
            tokenizer_dir = staging / "tokenizer"

            # The large converted weights and their exact upstream tokenizer are fetched together.
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix=f"model-{pair}") as pool:
                pack_download = pool.submit(_download_verified_pack, pack, archive)
                tokenizer_download = pool.submit(_save_upstream_tokenizer, pack, tokenizer_dir)
                pack_download.result()
                tokenizer_download.result()

            _extract_model_archive(archive, extracted)
            model_file = next(extracted.rglob("model.bin"), None)
            if model_file is None:
                raise RuntimeError(f"The {pair} model archive is missing model.bin.")
            for member in model_file.parent.iterdir():
                if member.name == "tokenizer":
                    continue
                target = staging / member.name
                if member.is_dir():
                    shutil.copytree(member, target, dirs_exist_ok=True)
                elif member.name != "tokenizer":
                    shutil.copy2(member, target)
            if not all((staging / name).is_file() for name in MODEL_FILES):
                raise RuntimeError(f"The {pair} model archive is missing required CTranslate2 files.")
            if not any(tokenizer_dir.iterdir()):
                raise RuntimeError(f"The {pair} tokenizer download returned no files.")

            backup = root / f".{pair}.old"
            if backup.exists():
                shutil.rmtree(backup)
            if paths.root.exists():
                paths.root.replace(backup)
            try:
                staging.replace(paths.root)
            except Exception:
                if backup.exists() and not paths.root.exists():
                    backup.replace(paths.root)
                raise
            if backup.exists():
                shutil.rmtree(backup)

    problem = paths.problem()
    if problem:
        raise RuntimeError(problem)
    touch_usage(pair, USAGE_PATH if root == PAIRS_DIR else root / "usage.json")
    log("translation", f"The {pair} translation model is ready.")
    return paths


def _save_upstream_tokenizer(pack: PreconvertedPack, destination: Path) -> None:
    from transformers import MarianTokenizer

    tokenizer = MarianTokenizer.from_pretrained(pack.upstream, revision=pack.upstream_revision)
    destination.mkdir(parents=True, exist_ok=True)
    tokenizer.save_pretrained(str(destination))


@dataclass(frozen=True)
class PairPaths:
    """Where one converted pair lives on disk."""

    root: Path

    @property
    def tokenizer(self) -> Path:
        return self.root / "tokenizer"

    def problem(self) -> str | None:
        """Why this pair cannot be used, or None when every file is in place."""
        if not self.root.is_dir():
            return f"The translation pair has not been prepared yet (no folder at {self.root})."
        missing = [name for name in MODEL_FILES if not (self.root / name).is_file()]
        if missing:
            return f"The translation pair {self.root.name} is incomplete (missing {', '.join(missing)})."
        if not self.tokenizer.is_dir():
            return f"The tokenizer folder is missing from {self.root}."
        if not any(self.tokenizer.iterdir()):
            return f"The tokenizer folder {self.tokenizer} is empty."
        return None


def pair_dir(pair: str, root: Path = PAIRS_DIR) -> PairPaths:
    return PairPaths(root / pair)


def route_for(source_language: str) -> tuple[str, ...]:
    return route_between(source_language, "zh-Hans")


# Pair IDs do not always spell their language endpoints (`romance-en` accepts Portuguese),
# so keep the graph explicit. Chinese script variants share the same translation-model node.
PAIR_ENDPOINTS: dict[str, tuple[str, str]] = {
    "en-zh": ("en", "zh"),
    "zh-en": ("zh", "en"),
    "de-zh": ("de", "zh"),
    "de-en": ("de", "en"),
    "ja-en": ("ja", "en"),
    "ko-en": ("ko", "en"),
    "ru-en": ("ru", "en"),
    "fr-en": ("fr", "en"),
    "es-en": ("es", "en"),
    "th-en": ("th", "en"),
    "id-en": ("id", "en"),
    "vi-en": ("vi", "en"),
    "tr-en": ("tr", "en"),
    "romance-en": ("pt", "en"),
    "en-de": ("en", "de"),
    "en-fr": ("en", "fr"),
    "en-es": ("en", "es"),
    "en-ru": ("en", "ru"),
    "en-vi": ("en", "vi"),
    "en-ja": ("en", "ja"),
    "en-ko": ("en", "ko"),
    "en-pt": ("en", "pt"),
    "en-id": ("en", "id"),
    "en-tr": ("en", "tr"),
}


def language_node(language: str) -> str:
    """Collapse Chinese script variants onto the shared Marian Chinese node."""
    return "zh" if language in {"zh", "zh-Hans", "zh-Hant"} else language


def route_between(
    source_language: str,
    target_language: str,
    available_pairs: set[str] | None = None,
) -> tuple[str, ...]:
    """Find the shortest installed-model route between two language nodes."""
    source = language_node(source_language)
    target = language_node(target_language)
    if source == target:
        return ()
    graph: dict[str, list[tuple[str, str]]] = {}
    for pair, (start, end) in PAIR_ENDPOINTS.items():
        if pair in HF_MODELS and (available_pairs is None or pair in available_pairs):
            graph.setdefault(start, []).append((end, pair))

    queue: list[tuple[str, tuple[str, ...]]] = [(source, ())]
    visited = {source}
    while queue:
        node, path = queue.pop(0)
        for next_node, pair in graph.get(node, []):
            if next_node in visited:
                continue
            next_path = (*path, pair)
            if next_node == target:
                return next_path
            visited.add(next_node)
            queue.append((next_node, next_path))
    return ()


# Keep the public route map for existing callers, but derive it from the model graph so the
# same pair routes are not maintained in two separate tables.
ROUTES: dict[str, tuple[str, ...]] = {
    language: route_between(language, "zh-Hans")
    for language in dict.fromkeys(source for source, _ in PAIR_ENDPOINTS.values())
    if language != "zh"
}


def runtime_route_between(
    source_language: str,
    target_language: str,
    root: Path = PAIRS_DIR,
) -> tuple[str, ...]:
    """Prefer already-installed and downloadable routes; retain the legacy route as fallback."""
    installed = {pair for pair in HF_MODELS if pair_dir(pair, root).problem() is None}
    try:
        downloadable = set(preconverted_catalog())
    except Exception as error:
        log("translation", f"Model catalog is unavailable; using locally prepared models: {error}")
        downloadable = set()
    if not downloadable:
        return route_between(source_language, target_language)
    route = route_between(source_language, target_language, installed | downloadable)
    return route or route_between(source_language, target_language)


def prefetch_translation_route(
    source_language: str,
    target_language: str,
    on_done: Callable[[str | None], None] | None = None,
) -> threading.Thread | None:
    """Download the selected route off the UI thread and optionally report its result."""
    def prepare() -> None:
        failure: str | None = None
        try:
            route = runtime_route_between(source_language, target_language)
            catalog = preconverted_catalog()
            missing = [
                pair
                for pair in route
                if pair in catalog and pair_dir(pair).problem() is not None
            ]
            unavailable = not catalog and any(
                pair_dir(pair).problem() is not None for pair in route
            )
            if unavailable:
                raise RuntimeError(
                    "The model list could not be reached. Check your internet connection and try again."
                )
            if not missing:
                return
            with ThreadPoolExecutor(
                max_workers=min(2, len(missing)), thread_name_prefix="translation-model"
            ) as pool:
                futures = [pool.submit(prepare_preconverted_pair, pair) for pair in missing]
                for future in futures:
                    future.result()
        except Exception as error:
            log("translation", f"Translation model download will retry when needed: {error}")
            failure = str(error)
        finally:
            if on_done:
                on_done(failure)

    if language_node(source_language) == language_node(target_language):
        if on_done:
            on_done(None)
        return None
    thread = threading.Thread(target=prepare, name="translation-model-prefetch", daemon=True)
    thread.start()
    return thread


def supported_languages() -> set[str]:
    return set(ROUTES) | {"zh-Hans", "zh-Hant"}


def read_usage(path: Path = USAGE_PATH) -> dict[str, float]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return {key: float(value) for key, value in data.items() if isinstance(value, (int, float))}


def write_usage(usage: dict[str, float], path: Path = USAGE_PATH) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(usage, indent=2, sort_keys=True) + "\n")
    except OSError:
        pass


def touch_usage(pair: str, path: Path = USAGE_PATH) -> None:
    usage = read_usage(path)
    usage[pair] = time.time()
    write_usage(usage, path)


def forget_unused(
    root: Path = PAIRS_DIR,
    usage_path: Path = USAGE_PATH,
    unused_after_days: int = UNUSED_AFTER_DAYS,
    now: float | None = None,
) -> list[str]:
    """Delete converted pairs unused for `unused_after_days`. Returns names removed."""
    now = time.time() if now is None else now
    cutoff = now - unused_after_days * 86400
    usage = read_usage(usage_path)
    removed = []
    if not root.is_dir():
        return removed
    for child in list(root.iterdir()):
        if not child.is_dir() or child.name not in HF_MODELS:
            continue
        last = usage.get(child.name, 0.0)
        if last <= 0:
            last = child.stat().st_mtime
        if last >= cutoff:
            continue
        shutil.rmtree(child, ignore_errors=True)
        usage.pop(child.name, None)
        removed.append(child.name)
        log("translation", f"removed unused pair {child.name}")
    if removed:
        write_usage(usage, usage_path)
    return removed


def prepare_pair(
    pair: str,
    root: Path = PAIRS_DIR,
    quantization: str = "int8",
    force: bool = False,
) -> PairPaths:
    """Download a Helsinki Opus-MT model and convert it to CTranslate2 under `root/<pair>`."""
    if pair not in HF_MODELS:
        raise ValueError(f"Unknown translation pair {pair!r}")
    paths = pair_dir(pair, root)
    if not force and paths.problem() is None:
        touch_usage(pair, USAGE_PATH if root == PAIRS_DIR else root / "usage.json")
        return paths

    model_id = HF_MODELS[pair]
    from ctranslate2.converters import TransformersConverter
    from transformers import MarianTokenizer

    root.mkdir(parents=True, exist_ok=True)
    usage_path = USAGE_PATH if root == PAIRS_DIR else root / "usage.json"
    log("translation", f"preparing pair {pair} from {model_id} ({quantization})")

    with tempfile.TemporaryDirectory(dir=root, prefix=f".{pair}-") as scratch:
        scratch_path = Path(scratch)
        model_out = scratch_path / "ct2"
        tok_out = scratch_path / "tokenizer"
        TransformersConverter(model_id).convert(str(model_out), quantization=quantization)
        MarianTokenizer.from_pretrained(model_id).save_pretrained(str(tok_out))
        # Assemble the final folder in scratch, then swap it in.
        final_staging = scratch_path / "final"
        shutil.copytree(model_out, final_staging)
        shutil.copytree(tok_out, final_staging / "tokenizer")
        if paths.root.exists():
            shutil.rmtree(paths.root)
        shutil.move(str(final_staging), str(paths.root))

    problem = paths.problem()
    if problem:
        raise RuntimeError(problem)
    touch_usage(pair, usage_path)
    log("translation", f"pair {pair} ready at {paths.root}")
    return paths


def ensure_pair(pair: str, root: Path = PAIRS_DIR, quantization: str = "int8") -> PairPaths:
    """Return a ready pair, downloading and converting it when it is missing."""
    paths = pair_dir(pair, root)
    usage_path = USAGE_PATH if root == PAIRS_DIR else root / "usage.json"
    if paths.problem() is None:
        touch_usage(pair, usage_path)
        return paths
    return prepare_pair(pair, root=root, quantization=quantization, force=False)
