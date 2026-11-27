"""The translation engine: Opus-MT (Marian) pairs run by CTranslate2 with INT8 weights.

    service = TranslationService()                       # ready; pairs load on first use
    service.translate("Welcome to Mondstadt!", "en")     # -> Chinese via en-zh
    service.translate("你好，旅行者！", "zh-Hans", target_language="en")  # -> English via zh-en

Each route uses one or two bilingual Helsinki-NLP models (see `pairs.py`). English is the pivot
for cross-language pairs that have matching models. Thai output and some other pairs are available
with llama.cpp when no Marian route exists.

How one hop runs (see `run_pair`):
    1. encode the text with that pair's Marian tokenizer
    2. let CTranslate2 translate
    3. decode the tokens back to text

Around that:
    * Chinese in, Chinese out: the model is skipped; only the script is converted if needed
    * long text is split into sentences (`splitting.py`) so none of it is cut off
    * finished translations are cached (`cache.py`)
    * prepared pairs are loaded as needed and forgotten after a month unused

The models run from disk after setup. The app downloads checksum-verified preconverted packs
when available; PyTorch is only needed to convert a pair that is not in that catalog
(`pairs.prepare_pair` / `scripts/prepare_translation_model.py`).
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from src.log import log
from src.services.translation.terms import get_glossary
from src.services.translation.terms.glossary import (
    normalize_mt_chinese,
    synchronize_translation,
)
from src.services.translation.cache import CacheKey, TranslationCache
from src.services.translation.config import TranslationConfig
from src.services.translation.pairs import (
    forget_unused,
    pair_dir,
    prepare_preconverted_pair,
    route_between,
    runtime_route_between,
    supported_languages,
)
from src.services.translation.splitting import split_sentences, split_text

# Chinese in the game: no translation, only the written form may need converting.
SIMPLIFIED_SOURCES = {"zh-Hans"}
CHINESE_SOURCES = {"zh-Hans", "zh-Hant"}

# Titles kept capitalized before a `[1]` name placeholder so Marian translates "Captain [1]" -> "琴上尉".
_HONORIFICS = frozenset(
    {
        "Captain",
        "Master",
        "Grand",
        "Acting",
        "Lord",
        "Lady",
        "Sir",
        "Miss",
        "Mr",
        "Mrs",
        "Ms",
        "General",
        "Chief",
        "Boss",
        "Sister",
        "Brother",
        "Father",
        "Mother",
        "Uncle",
        "Auntie",
        "Aunt",
        "Doctor",
        "Dr",
        "Professor",
        "Archon",
        "Archons",
        "Knight",
        "Knights",
    }
)
_ENGLISH_WORD = re.compile(r"\b[A-Za-z][a-zA-Z'’]*\b")
_LEFTOVER_ENGLISH = re.compile(r"[A-Za-z][A-Za-z'’-]*(?:\s+[A-Za-z][A-Za-z'’-]*)*")


# Real-world proper nouns that never appear in Genshin and that `opus-mt-en-zh` / `de-zh`
# translate into known Chinese transliterations in any grammatical position.
_EN_ZH_ANCHORS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Bob", ("鲍勃", "鲍伯", "巴布")),
    ("Peter", ("彼得", "皮特")),
    ("Seattle", ("西雅图",)),
    ("Denver", ("丹佛",)),
    ("Miami", ("迈阿密",)),
    ("Detroit", ("底特律",)),
    ("Chicago", ("芝加哥",)),
    ("Carl", ("卡尔",)),
)


def _apply_en_zh_anchors(text: str, slot_count: int) -> str:
    """Swap `[1]`..`[8]` for proper-noun anchors, absorbing a preceding English `the `."""
    limit = min(slot_count, len(_EN_ZH_ANCHORS))
    for index in range(limit):
        eng_anchor, _ = _EN_ZH_ANCHORS[index]
        tag = rf"\[\s*{index + 1}\s*\]"
        # "the Bob" means a ship/hotel in English ("鲍勃号"/"鲍勃酒店"); Chinese has no "the".
        text = re.sub(rf"\bthe\s+{tag}", eng_anchor, text, flags=re.IGNORECASE)
        text = re.sub(tag, eng_anchor, text)
    return text


def _restore_en_zh_anchors(text: str, slots: list[str]) -> str:
    """Swap Chinese/English anchor words back to the official Genshin Chinese terms."""
    limit = min(len(slots), len(_EN_ZH_ANCHORS))
    for index in range(limit):
        eng_anchor, zh_anchors = _EN_ZH_ANCHORS[index]
        chinese = slots[index]
        for zh_anchor in zh_anchors:
            text = text.replace(zh_anchor, chinese)
        text = re.sub(rf"\b{eng_anchor}\b", chinese, text, flags=re.IGNORECASE)
    return text


def _lowercase_mid_sentence_unknowns(masked: str) -> str:
    """Lowercase mid-sentence Title-Case English words after glossary terms were masked.

    Genshin capitalizes every word of dish/item names ("Venison Steak", "Windwheel Asters").
    Once known glossary terms become anchors, remaining capitalized common words ("Venison") look
    like foreign surnames to Opus-MT `en-zh` and get copied in English unless lowercased.
    """
    anchor_words = {eng for eng, _ in _EN_ZH_ANCHORS}
    first_word_done = False

    def repl(match: re.Match[str]) -> str:
        nonlocal first_word_done
        word = match.group(0)
        if not first_word_done:
            first_word_done = True
            return word
        if word == "I" or word[:1] == "I" and not word[1:2].isalpha() or word in _HONORIFICS or word in anchor_words:
            return word
        return word.lower()

    return _ENGLISH_WORD.sub(repl, masked)


def _preserve_sentence_end(source_sentence: str, translated_sentence: str) -> str:
    """Restore sentence-ending punctuation when Marian drops a trailing period between sentences."""
    src = source_sentence.rstrip()
    # Collapse Marian's rambling dot runs (`嗯。.. ..。` -> `嗯……`) on ellipses.
    out = re.sub(r"[。\.．…]{2,}(?:\s*[。\.．…]+)*", "……", translated_sentence.rstrip())
    if not src or not out:
        return out
    if src.endswith(("...", "…")) and not out.endswith("……"):
        return out.rstrip("。.，, ") + "……"
    last = src[-1]
    if last in ".!?…？！。" and out[-1] not in "。！？!?….":
        if last in "?？":
            return out + "？"
        if last in "!！":
            return out + "！"
        return out + "。"
    return out


class TranslationError(Exception):
    """Something went wrong while translating."""


class ModelUnavailable(TranslationError):
    """A pair is missing, damaged, or could not be loaded. The message says what to do."""


class UnsupportedLanguage(TranslationError, ValueError):
    """The source language is not one we have a route for."""


@dataclass(frozen=True)
class Translation:
    """The result for one text."""

    text: str  # the Chinese translation; the original text when `error` is set
    cached: bool = False  # came from the cache, no model run
    error: str | None = None  # why translating failed; None when it worked

    @property
    def ok(self) -> bool:
        return self.error is None


@lru_cache(maxsize=4)
def converter(mode: str):
    """An OpenCC converter ("s2t" = Simplified to Traditional, "t2s" = the reverse)."""
    from opencc import OpenCC

    return OpenCC(mode)


def to_script(text: str, traditional: bool, from_traditional: bool | None = None) -> str:
    """Write Chinese `text` in the wanted script."""
    if not text or from_traditional == traditional:
        return text
    return converter("s2t" if traditional else "t2s").convert(text)


# Marian often writes Chinese with Western punctuation ("你好,世界!"). These become Chinese marks.
FULLWIDTH = {",": "，", "!": "！", "?": "？", ";": "；", ":": "：", "(": "（", ")": "）"}


def is_cjk(character: str) -> bool:
    return "\u4e00" <= character <= "\u9fff"


def chinese_punctuation(text: str) -> str:
    """Use Chinese punctuation where a mark sits next to Chinese text."""
    if not any(is_cjk(character) for character in text):
        return text
    marks = set(FULLWIDTH) | {"."}
    result = []
    for index, character in enumerate(text):
        if character not in marks:
            result.append(character)
            continue
        before = text[index - 1] if index else ""
        after = text[index + 1] if index + 1 < len(text) else ""
        at_end = index == len(text) - 1
        if character == ".":
            replace = (is_cjk(before) or (at_end and not before.isdigit())) and not after.isdigit()
            result.append("。" if replace else character)
        else:
            replace = is_cjk(before) or is_cjk(after) or at_end
            result.append(FULLWIDTH[character] if replace else character)
    return "".join(result)


def check_language(
    source_language: str,
    target_language: str = "zh-Hans",
    pairs_dir: Path | None = None,
) -> tuple[str, ...]:
    """The available bilingual-model hops for a source/target language pair."""
    if source_language not in supported_languages() or target_language not in supported_languages():
        supported = ", ".join(sorted(supported_languages()))
        raise UnsupportedLanguage(
            f"Unsupported language pair {source_language!r} → {target_language!r} (known: {supported})"
        )
    route = (
        runtime_route_between(source_language, target_language, pairs_dir)
        if pairs_dir is not None
        else route_between(source_language, target_language)
    )
    if route or source_language == target_language or (
        source_language in CHINESE_SOURCES and target_language in CHINESE_SOURCES
    ):
        return route
    raise UnsupportedLanguage(
        f"Marian has no prepared route for {source_language} → {target_language}. "
        "Choose llama.cpp for this language pair, or prepare a Marian route."
    )


@dataclass
class LoadedPair:
    """One converted Opus-MT pair, ready to run."""

    name: str
    engine: object
    tokenizer: object


class TranslationService:
    """Translates dialogue between routes available in Marian. Create it once per session.

    Safe to call from several threads: the model runs one request at a time. Pairs load lazily.
    """

    def __init__(
        self,
        pairs_dir: str | Path | None = None,
        device: str | None = None,
        compute_type: str | None = None,
        *,
        config: TranslationConfig | None = None,
        # Tests inject ready-made hops: {"en-zh": (engine, tokenizer), ...}
        pairs: dict[str, tuple[object, object]] | None = None,
        # Back-compat for old tests that passed a single engine + tokenizer.
        engine=None,
        tokenizer=None,
        model_path: str | Path | None = None,  # ignored; kept so old call sites do not crash
        tokenizer_path: str | Path | None = None,
        # None = process-wide glossary. Tests pass an empty TermGlossary so names are not rewritten.
        glossary=None,
    ) -> None:
        given = {
            "pairs_dir": Path(pairs_dir) if pairs_dir else None,
            "device": device,
            "compute_type": compute_type,
        }
        # Old call sites passed model_path as the first positional (a missing folder). Treat that
        # as pairs_dir when pairs_dir was not set separately.
        if given["pairs_dir"] is None and model_path is not None and pairs is None and engine is None:
            given["pairs_dir"] = Path(model_path)
        self.config = replace(config or TranslationConfig(), **{k: v for k, v in given.items() if v})
        self.beam_size = self.config.beam_size
        self.cache = TranslationCache(self.config.cache_size)
        self.lock = threading.Lock()
        self.model_runs = 0
        self.loaded: dict[str, LoadedPair] = {}

        if engine is not None and tokenizer is not None:
            # One fake hop covering every route key the tests ask for.
            self.loaded["en-zh"] = LoadedPair("en-zh", engine, tokenizer)
            for name in (
                "de-zh",
                "zh-en",
                "de-en",
                "ja-en",
                "ko-en",
                "ru-en",
                "fr-en",
                "es-en",
                "th-en",
                "id-en",
                "vi-en",
                "tr-en",
                "romance-en",
                "en-de",
                "en-fr",
                "en-es",
                "en-ru",
                "en-vi",
                "en-ja",
                "en-ko",
                "en-pt",
                "en-id",
                "en-tr",
            ):
                self.loaded[name] = LoadedPair(name, engine, tokenizer)
            self._test_mode = True
        elif pairs is not None:
            for name, (pair_engine, pair_tokenizer) in pairs.items():
                self.loaded[name] = LoadedPair(name, pair_engine, pair_tokenizer)
            self._test_mode = True
        else:
            self._test_mode = False
            forget_unused(self.config.pairs_dir)
            # Pair files are validated when that route is first requested. An incomplete
            # en-zh folder must not prevent a valid zh-en request (or any other route) from
            # loading and working.

        # Fake engines must not pull in the real 7k-term glossary (breaks expected "译Paimon").
        from src.services.translation.terms import TermGlossary

        if glossary is not None:
            self.glossary = glossary
        elif self._test_mode:
            # Empty index and no live wiki calls — fake engines assert on raw MT output.
            self.glossary = TermGlossary(wiki_fetch=False)
        else:
            self.glossary = get_glossary()

    @classmethod
    def from_config(cls, config: TranslationConfig, **kwargs) -> TranslationService:
        return cls(config=config, **kwargs)

    # ----- loading -----

    def load_pair(self, pair: str) -> LoadedPair:
        """Load one pair into memory, downloading it first when needed."""
        with self.lock:
            if pair in self.loaded:
                return self.loaded[pair]
        if self._test_mode:
            raise ModelUnavailable(f"Test harness has no pair {pair!r}")
        paths = pair_dir(pair, self.config.pairs_dir)
        problem = paths.problem()
        if problem:
            try:
                paths = prepare_preconverted_pair(pair, root=self.config.pairs_dir)
            except Exception as error:
                raise ModelUnavailable(
                    f"{problem} Automatic download failed ({error}). If this pair is not in the "
                    "preconverted catalog, prepare it once with: "
                    f"uv run --no-dev --group models python scripts/prepare_translation_model.py --pair {pair}"
                ) from error
        from src.services.translation.pairs import touch_usage

        touch_usage(pair, self.config.pairs_dir / "usage.json")
        try:
            import ctranslate2
            from transformers import MarianTokenizer

            engine = ctranslate2.Translator(
                str(paths.root),
                device=self.config.device,
                compute_type=self.config.compute_type,
                inter_threads=self.config.inter_threads,
                intra_threads=self.config.intra_threads,
            )
            # MarianTokenizer, not AutoTokenizer: AutoTokenizer can pull torch in, and the app
            # must run translation with CTranslate2 alone after a pair is prepared.
            tokenizer = MarianTokenizer.from_pretrained(str(paths.tokenizer), local_files_only=True)
        except MemoryError as error:
            raise ModelUnavailable("Not enough memory to load the translation model.") from error
        except Exception as error:
            raise ModelUnavailable(
                f"The translation pair {pair} could not be loaded ({error}). "
                f"Rebuild it with: uv run --no-dev --group models python scripts/prepare_translation_model.py --pair {pair} --force"
            ) from error
        loaded = LoadedPair(pair, engine, tokenizer)
        with self.lock:
            self.loaded[pair] = loaded
        return loaded

    # ----- public API -----

    def translate(
        self,
        text: str,
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> str:
        """Translate one text. On failure returns the original text."""
        return self.translate_batch([text], source_language, traditional_chinese, target_language)[0]

    def translate_batch(
        self,
        texts: list[str],
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> list[str]:
        results = self.translate_batch_detailed(texts, source_language, traditional_chinese, target_language)
        for result in results:
            if result.error:
                log("translation", f"translation failed, keeping the original text: {result.error}")
        return [result.text for result in results]

    def translate_detailed(
        self,
        text: str,
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> Translation:
        return self.translate_batch_detailed([text], source_language, traditional_chinese, target_language)[0]

    def translate_batch_detailed(
        self,
        texts: list[str],
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> list[Translation]:
        """Translate several texts and say, for each one, whether it was cached or failed."""
        chinese_target = target_language in CHINESE_SOURCES
        effective_target = (
            "zh-Hant" if chinese_target and (traditional_chinese or target_language == "zh-Hant")
            else "zh-Hans" if chinese_target
            else target_language
        )
        route = check_language(
            source_language,
            effective_target,
            None if self._test_mode else self.config.pairs_dir,
        )
        results: list[Translation | None] = [None] * len(texts)
        wanted: dict[str, list[int]] = {}
        for index, raw in enumerate(texts):
            text = " ".join(raw.split())
            if not text:
                results[index] = Translation("")
            elif source_language in CHINESE_SOURCES and chinese_target:
                converted = to_script(
                    text,
                    effective_target == "zh-Hant",
                    source_language not in SIMPLIFIED_SOURCES,
                )
                results[index] = Translation(converted)
            else:
                if source_language == effective_target:
                    results[index] = Translation(text)
                    continue
                # Genshin's glossary stores Chinese target forms, so use it only for Chinese.
                direct = self.glossary.lookup(text, source_language) if chinese_target else None
                if direct is not None:
                    finished = to_script(direct, effective_target == "zh-Hant")
                    self.cache.put(
                        CacheKey(source_language, effective_target, text, traditional_chinese), finished
                    )
                    results[index] = Translation(finished)
                    continue
                cached = self.cache.get(CacheKey(source_language, effective_target, text, traditional_chinese))
                if cached is not None:
                    results[index] = Translation(cached, cached=True)
                else:
                    wanted.setdefault(text, []).append(index)

        if wanted:
            originals = list(wanted)
            for text, translation in zip(
                originals,
                self.run_texts(
                    originals,
                    route,
                    effective_target == "zh-Hant",
                    source_language,
                    effective_target,
                ),
            ):
                if translation.ok:
                    self.cache.put(
                        CacheKey(source_language, effective_target, text, traditional_chinese), translation.text
                    )
                for index in wanted[text]:
                    results[index] = translation
        return [result for result in results if result is not None]

    # ----- the model -----

    def _protect_pivot_english(self, text: str, slots: list[str]) -> str:
        """Second-stage glossary pass on intermediate English from `*-en` pivot hops.

        Catches terms that were inflected in Russian/Korean/Turkish/French/Spanish/Thai in the
        first hop (`Драконьего хребта` -> `Dragonspine`) once the `*-en` model normalizes them.
        """
        anchor_words = {eng.lower() for eng, _ in _EN_ZH_ANCHORS}
        hits = [
            hit
            for hit in self.glossary.find(text, "en")
            if hit.source.lower() not in anchor_words
        ]
        if not hits:
            return text
        parts: list[str] = []
        cursor = 0
        for hit in hits:
            idx = len(slots)
            replacement = _EN_ZH_ANCHORS[idx][0] if idx < len(_EN_ZH_ANCHORS) else f"[{idx + 1}]"
            parts.append(text[cursor : hit.start])
            parts.append(replacement)
            slots.append(hit.chinese)
            cursor = hit.end
        parts.append(text[cursor:])
        return "".join(parts)

    def run_texts(
        self,
        texts: list[str],
        route: tuple[str, ...],
        traditional: bool,
        source_language: str = "en",
        target_language: str = "zh-Hans",
    ) -> list[Translation]:
        """Translate texts that are not cached. Never raises: failures become `Translation.error`.

        Each text is split into sentences first so Marian cannot drop trailing sentences, and
        known Genshin terms in every language are anchored before the first hop (plus a second
        pass on intermediate pivot English) and restored as official Chinese afterwards.
        """
        if target_language not in CHINESE_SOURCES:
            return self._run_texts_other_target(texts, route, source_language, target_language)

        sentences_per_text: list[list[str]] = [
            split_sentences(text, source_language) or [text] for text in texts
        ]
        flat_originals: list[str] = []
        flat_masked: list[str] = []
        flat_slots: list[list[str]] = []
        for sentences in sentences_per_text:
            for sentence in sentences:
                masked, slots = self.glossary.protect(sentence, source_language)
                if not self._test_mode and slots:
                    # Swap `[1]`..`[8]` to proper-noun anchors BEFORE the first hop too, so
                    # `id-en` (`% 2`), `vi-en` (`[一]`), `de-zh`, `ja-en`, `ko-en`, `ru-en`, etc.
                    # pass them cleanly instead of mangling or dropping bracketed numbers.
                    masked = _apply_en_zh_anchors(masked, len(slots))
                flat_originals.append(sentence)
                flat_masked.append(masked)
                flat_slots.append(list(slots))

        try:
            current = list(flat_masked)
            used_anchors = not self._test_mode
            for pair in route:
                if not self._test_mode and pair == "en-zh":
                    next_current: list[str] = []
                    for piece, slots in zip(current, flat_slots):
                        if source_language != "en":
                            piece = self._protect_pivot_english(piece, slots)
                        # Absorb "the <Anchor>" on intermediate pivot English too (`the Seattle` -> `Seattle`).
                        for eng_anchor, _ in _EN_ZH_ANCHORS[: len(slots)]:
                            piece = re.sub(
                                rf"\bthe\s+{re.escape(eng_anchor)}\b",
                                eng_anchor,
                                piece,
                                flags=re.IGNORECASE,
                            )
                        next_current.append(_lowercase_mid_sentence_unknowns(piece))
                    current = next_current
                current = self.run_pair(current, pair)
        except Exception as error:
            message = str(error) or type(error).__name__
            return [Translation(text, error=message) for text in texts]

        restored_sentences: list[str] = []
        for orig_sent, trans_sent, slots in zip(flat_originals, current, flat_slots):
            if not self._test_mode and not any(c.isalnum() for c in orig_sent):
                restored_sentences.append(re.sub(r"\.{2,}|…+", "……", orig_sent.strip()))
                continue
            if not trans_sent.strip():
                restored_sentences.append("")
                continue
            raw_out = trans_sent.strip()
            if used_anchors and slots:
                raw_out = _restore_en_zh_anchors(raw_out, slots)
            restored = self.glossary.restore(raw_out, slots)
            if not self._test_mode and any(is_cjk(c) for c in restored) and _LEFTOVER_ENGLISH.search(restored):
                restored = self._translate_leftover_english(restored)
            synced = synchronize_translation(self.glossary, orig_sent, restored, source_language)
            if not self._test_mode and len(flat_originals) > 0:
                synced = _preserve_sentence_end(orig_sent, synced)
            restored_sentences.append(synced)

        results: list[Translation] = []
        cursor = 0
        for original, sentences in zip(texts, sentences_per_text):
            count = len(sentences)
            joined = "".join(restored_sentences[cursor : cursor + count]).strip()
            cursor += count
            if joined:
                finished = chinese_punctuation(normalize_mt_chinese(joined))
                results.append(Translation(to_script(finished, traditional)))
            else:
                results.append(Translation(original, error="the model returned an empty translation"))
        return results

    def _run_texts_other_target(
        self,
        texts: list[str],
        route: tuple[str, ...],
        source_language: str,
        target_language: str,
    ) -> list[Translation]:
        """Translate through available pairs without applying Chinese-only glossary cleanup."""
        sentences_per_text = [split_sentences(text, source_language) or [text] for text in texts]
        flat = [sentence for sentences in sentences_per_text for sentence in sentences]
        try:
            current = flat
            for pair in route:
                current = self.run_pair(current, pair)
        except Exception as error:
            message = str(error) or type(error).__name__
            return [Translation(text, error=message) for text in texts]

        joiner = "" if target_language in {"ja", "zh-Hans", "zh-Hant"} else " "
        results: list[Translation] = []
        cursor = 0
        for original, sentences in zip(texts, sentences_per_text):
            translated = joiner.join(current[cursor : cursor + len(sentences)]).strip()
            cursor += len(sentences)
            results.append(
                Translation(translated)
                if translated
                else Translation(original, error="the model returned an empty translation")
            )
        return results

    def _translate_leftover_english(self, text: str) -> str:
        """Translate stray 3+ letter English spans that Marian copied into a Chinese sentence."""
        spans = [m.group(0).strip() for m in _LEFTOVER_ENGLISH.finditer(text) if len(m.group(0).strip()) >= 3]
        if not spans:
            return text
        try:
            loaded = self.load_pair("en-zh")
            translated = self.run_model([span.lower() for span in spans], loaded)
        except Exception:
            return text
        mapping = {
            span: out.strip().rstrip("。.!?！？，, ")
            for span, out in zip(spans, translated)
            if out.strip() and any(is_cjk(c) for c in out)
        }
        if not mapping:
            return text

        def repl(match: re.Match[str]) -> str:
            span = match.group(0).strip()
            return mapping.get(span, match.group(0))

        return _LEFTOVER_ENGLISH.sub(repl, text)

    def run_pair(self, texts: list[str], pair: str) -> list[str]:
        """One bilingual hop for every sentence piece. Long sentences are split so nothing is cut off."""
        loaded = self.load_pair(pair)
        pieces_per_text = self.split_all(texts, loaded)
        flat = [piece for pieces in pieces_per_text for piece in pieces]
        outputs = self.run_model(flat, loaded)
        # Chinese has no spaces between clauses; a pivot hop (e.g. ja-en) produces English.
        joiner = "" if pair.endswith("-zh") else " "
        results = []
        position = 0
        for pieces in pieces_per_text:
            results.append(joiner.join(outputs[position : position + len(pieces)]))
            position += len(pieces)
        return results

    def split_all(self, texts: list[str], loaded: LoadedPair) -> list[list[str]]:
        with self.lock:
            tokenizer = loaded.tokenizer

            def count(piece: str) -> int:
                return len(tokenizer.encode(piece))

            return [split_text(text, count, self.config.max_input_tokens) for text in texts]

    def run_model(self, pieces: list[str], loaded: LoadedPair) -> list[str]:
        """Run CTranslate2 over short pieces and return the decoded text for each."""
        if not pieces:
            return []
        with self.lock:
            tokenizer = loaded.tokenizer
            # Marian + CTranslate2 wants the tokenizer's tokens as-is, including the trailing
            # </s>. Stripping it makes the model ramble and repeat itself.
            sources = [tokenizer.convert_ids_to_tokens(tokenizer.encode(piece)) for piece in pieces]
            sources = [source or ["</s>"] for source in sources]
            self.model_runs += 1
            if self._test_mode:
                results = loaded.engine.translate_batch(
                    sources,
                    beam_size=self.beam_size,
                    max_decoding_length=self.config.max_decoding_length,
                )
            else:
                # Cap decoding length proportional to the longest source piece and penalize
                # repeated 3-grams so Marian cannot ramble boilerplate on short interjections.
                longest = max(len(source) for source in sources)
                max_len = min(self.config.max_decoding_length, max(16, longest * 3))
                results = loaded.engine.translate_batch(
                    sources,
                    beam_size=self.beam_size,
                    max_decoding_length=max_len,
                    repetition_penalty=1.2,
                    no_repeat_ngram_size=3,
                )
            outputs = []
            for result in results:
                tokens = result.hypotheses[0]
                ids = tokenizer.convert_tokens_to_ids(tokens)
                outputs.append(tokenizer.decode(ids, skip_special_tokens=True))
            return outputs
