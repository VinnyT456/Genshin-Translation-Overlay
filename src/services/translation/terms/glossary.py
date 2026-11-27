"""Offline Genshin term map: source-language surface → official Chinese.

`genshin_terms.json` and the wiki SQLite cache are queried in parallel. When both hit,
`pick_best` scores the candidates (agreement, pure CJK, official wiki table vs community
JSON, boost for languages where Opus-MT is weak like Russian) and keeps the winner.

Used by `TranslationService` to look up whole strings (speaker names) and to mask
in-sentence terms with placeholders before Opus-MT, then restore the Chinese forms.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from src.log import log
from src.paths import BUNDLED_TERMS, TERMS_DIR

# Back-compat aliases for scripts that imported the old names.
BUNDLED_DATA = BUNDLED_TERMS

# capture/languages codes → fields used in data.json / wiki rows.
# Each language indexes its own column (`wiki.sqlite` covers all 15 languages); whole-string
# speaker `lookup()` falls back to English when a name was left untranslated in the game.
SOURCE_FIELDS: dict[str, tuple[str, ...]] = {
    "en": ("en",),
    "ja": ("ja",),
    "zh-Hans": ("zhCN",),
    "zh-Hant": ("zhTW",),
    "id": ("id",),
    "de": ("de",),
    "fr": ("fr",),
    "es": ("es",),
    "ru": ("ru",),
    "ko": ("ko",),
    "vi": ("vi",),
    "th": ("th",),
    "tr": ("tr",),
    "it": ("it",),
    "pt": ("pt",),
}

LATIN_SOURCES = frozenset(
    {"en", "de", "fr", "es", "id", "vi", "tr", "it", "pt", "ru"}
)

# Opus-MT proper nouns are often worst here — prefer the wiki's official language table.
WEAK_MT_LANGUAGES = frozenset({"ru", "th", "vi", "id", "tr", "ko"})

JSON_SOURCE = "json"
WIKI_SOURCE = "wiki"

# 1-indexed bracketed numbers (`[1]`, `[2]`, ...) match Wikipedia citation markers in Opus-MT's
# training data, so Marian preserves them across both direct (`en-zh`) and pivot (`ja-en` -> `en-zh`)
# hops without dropping Chinese characters or hallucinating underscores.
BRACKET_PLACEHOLDER = "[{0}]"
PLACEHOLDER = "⟦GSHN{0:04d}⟧"
LEGACY_PLACEHOLDER = "⟦G{0}⟧"
# Marian often turns legacy `⟦G0⟧` into `GO` on the en-zh hop.
_MARIAN_GLOSS = re.compile(r"⟦?\s*G(?:SHN)?(\d+)\s*⟧?", re.IGNORECASE)


def placeholder_forms(index: int) -> tuple[str, ...]:
    """All spellings that should become `slots[index]` during `restore`."""
    forms = [
        BRACKET_PLACEHOLDER.format(index + 1),
        PLACEHOLDER.format(index),
        LEGACY_PLACEHOLDER.format(index),
        f"GSHN{index:04d}",
    ]
    if index == 0:
        forms.extend(("GO", "G0"))
    else:
        forms.append(f"G{index}")
    seen: set[str] = set()
    ordered: list[str] = []
    for form in forms:
        if form not in seen:
            seen.add(form)
            ordered.append(form)
    return tuple(ordered)
# "Blanche(Mondstadt)" → also index "Blanche".
PAREN_SUFFIX = re.compile(r"\s*[\(（][^)）]+[\)）]\s*$")


@dataclass(frozen=True)
class TermHit:
    """One glossary match inside a string."""

    start: int
    end: int
    source: str  # matched surface text in the line
    chinese: str
    origin: str = JSON_SOURCE  # json | wiki


@dataclass(frozen=True)
class TermCandidate:
    """One source's answer for the same query / span."""

    chinese: str
    origin: str  # json | wiki
    surface: str = ""


def clean_surface(text: str) -> str:
    """Strip OCR-ish whitespace; keep inner spaces for multi-word English names."""
    return " ".join(text.split()).strip()


def base_surface(text: str) -> str:
    """Drop a trailing parenthetical used only to disambiguate glossary keys."""
    return PAREN_SUFFIX.sub("", text).strip()


def index_key(surface: str, latin: bool) -> str:
    surface = clean_surface(surface)
    return surface.lower() if latin else surface


def is_pure_chinese(text: str) -> bool:
    """True when `text` is usable as an official Chinese name (hanzi, middle dots)."""
    if not text:
        return False
    return all("\u4e00" <= character <= "\u9fff" or character in "·・ー—-" for character in text)


def score_candidate(candidate: TermCandidate, *, source_language: str) -> float:
    """Higher = better Chinese form for this game language."""
    score = 0.0
    score += min(len(candidate.surface), 48)  # longer matched surface usually more precise
    if is_pure_chinese(candidate.chinese):
        score += 25
    else:
        score -= 10  # reject romanization leftovers when a hanzi rival exists
    # Official wiki language tables beat community JSON when MT already mangles names.
    if source_language in WEAK_MT_LANGUAGES:
        score += 20 if candidate.origin == WIKI_SOURCE else 8
    else:
        score += 12 if candidate.origin == WIKI_SOURCE else 10
    return score


def pick_best(
    candidates: list[TermCandidate],
    *,
    source_language: str,
) -> TermCandidate | None:
    """Choose the winning Chinese form when JSON and wiki both (or either) answer."""
    usable = [candidate for candidate in candidates if candidate.chinese]
    if not usable:
        return None
    # Same Chinese from both sources: strong consensus, prefer that form (wiki origin tag).
    chinese_forms = {candidate.chinese for candidate in usable}
    if len(chinese_forms) == 1:
        wiki = next((candidate for candidate in usable if candidate.origin == WIKI_SOURCE), None)
        return wiki or usable[0]
    return max(usable, key=lambda candidate: score_candidate(candidate, source_language=source_language))


class TermGlossary:
    """Longest-match term index: JSON + wiki compete per lookup."""

    def __init__(self, *, wiki_fetch: bool = False) -> None:
        # language code -> {index_key: chinese_simplified}  (genshin_terms.json + user override)
        self.primary: dict[str, dict[str, str]] = {}
        # Same shape, filled from the wiki SQLite done rows loaded at startup.
        self.wiki: dict[str, dict[str, str]] = {}
        self.primary_surfaces: dict[str, list[str]] = {}
        self.wiki_surfaces: dict[str, list[str]] = {}
        self.entry_count = 0
        self.loaded_from: list[str] = []
        # Kept so existing callers still work. The glossary never scrapes the wiki or queries
        # SQLite per lookup any more; unknown names go to the Marian model.
        self.wiki_fetch = wiki_fetch

    def load(self) -> None:
        """Load JSON + wiki indexes side by side (neither is a fallback chain)."""
        self.primary.clear()
        self.wiki.clear()
        self.primary_surfaces.clear()
        self.wiki_surfaces.clear()
        self.entry_count = 0
        self.loaded_from = []

        for path, label in (
            (BUNDLED_TERMS, "genshin_terms.json"),
            (TERMS_DIR / "data.json", "user terms override"),
        ):
            entries = read_entries(path)
            if not entries:
                continue
            before = self.entry_count
            for entry in entries:
                self.add_entry(entry, into=self.primary)
            self.loaded_from.append(f"{label} (+{self.entry_count - before})")

        wiki_count = self.load_wiki_cache()
        if wiki_count:
            self.loaded_from.append(f"wiki sqlite (+{wiki_count})")

        self.rebuild_surfaces()
        if self.loaded_from:
            log("terms", f"loaded {self.entry_count} surfaces from {', '.join(self.loaded_from)}")
        else:
            log("terms", "no terminology files found")

    def load_wiki_cache(self) -> int:
        """Index finished wiki SQLite rows. Returns how many new surfaces were added."""
        db_path = TERMS_DIR / "wiki.sqlite"
        if not db_path.is_file():
            return 0
        from src.services.translation.terms import wiki_store

        before = self.entry_count
        try:
            connection = wiki_store.connect(db_path)
            for entry in wiki_store.iter_done_entries(connection):
                self.add_entry(entry, into=self.wiki)
            connection.close()
        except Exception as error:  # corrupt db should not break translation
            log("terms", f"wiki sqlite unreadable: {error}")
            return 0
        return self.entry_count - before

    def rebuild_surfaces(self) -> None:
        for language, table in self.primary.items():
            self.primary_surfaces[language] = sorted(table, key=len, reverse=True)
        for language, table in self.wiki.items():
            self.wiki_surfaces[language] = sorted(table, key=len, reverse=True)

    def add_entry(self, entry: dict, *, into: dict[str, dict[str, str]]) -> None:
        """Index one multilingual record into `into` (primary or wiki map)."""
        raw_zh = str(entry.get("zhCN") or entry.get("zh-Hans") or "")
        # Entries like "七神 / 尘世七执政" carry synonyms separated by "/"; keep the primary form.
        zh = clean_surface(raw_zh.split("/")[0])
        if not zh:
            return
        for language, fields in SOURCE_FIELDS.items():
            latin = language in LATIN_SOURCES or language == "en"
            for field in fields:
                raw = entry.get(field)
                if not raw or not isinstance(raw, str):
                    continue
                self.add_surface(into, language, raw, zh, latin=latin)
            variants = entry.get("variants") or {}
            if isinstance(variants, dict):
                for field in fields:
                    for variant in variants.get(field) or []:
                        if isinstance(variant, str) and variant.strip():
                            self.add_surface(into, language, variant, zh, latin=latin)

    def add_surface(
        self,
        into: dict[str, dict[str, str]],
        language: str,
        surface: str,
        chinese: str,
        *,
        latin: bool,
    ) -> None:
        surface = clean_surface(surface)
        if not surface:
            return
        table = into.setdefault(language, {})
        forms = {surface, base_surface(surface)}
        if language == "ko" and " " in surface:
            # Korean players and dialogue often omit spaces inside transliterated names
            # (`드래곤 스파인` -> `드래곤스파인`).
            forms.add(surface.replace(" ", ""))
            forms.add(base_surface(surface).replace(" ", ""))
        for form in forms:
            if not form:
                continue
            if len(form) < 2 and not (language == "ko" and "\uac00" <= form[0] <= "\ud7a3"):
                continue
            if latin and len(form) < 3 and form.isalpha():
                continue
            key = index_key(form, latin)
            if key not in table:
                self.entry_count += 1
            # Later primary files (user override) overwrite; wiki rows fill gaps only at lookup.
            table[key] = chinese

    def candidates_for(self, text: str, source_language: str) -> list[TermCandidate]:
        """JSON and wiki answers for an exact surface, collected in parallel (no short-circuit)."""
        text = clean_surface(text)
        if not text:
            return []
        latin = source_language in LATIN_SOURCES or source_language == "en"
        keys = (index_key(text, latin), index_key(base_surface(text), latin))
        candidates: list[TermCandidate] = []
        for origin, table in (
            (JSON_SOURCE, self.primary.get(source_language)),
            (WIKI_SOURCE, self.wiki.get(source_language)),
        ):
            if not table:
                continue
            for key in keys:
                chinese = table.get(key)
                if chinese:
                    candidates.append(TermCandidate(chinese=chinese, origin=origin, surface=text))
                    break
        return candidates

    def lookup(self, text: str, source_language: str) -> str | None:
        """Chinese for a whole string from the loaded indexes, or None when neither knows it.

        On a miss the caller translates the text with the Marian model. When a non-English
        game keeps an English speaker name verbatim, falls back to the English index.
        """
        text = clean_surface(text)
        if not text:
            return None
        winner = pick_best(self.candidates_for(text, source_language), source_language=source_language)
        if winner is not None:
            return winner.chinese
        if source_language != "en":
            fallback = pick_best(self.candidates_for(text, "en"), source_language=source_language)
            if fallback is not None:
                return fallback.chinese
        return None

    def find(self, text: str, source_language: str) -> list[TermHit]:
        """Non-overlapping longest matches; JSON and wiki compete on the same span."""
        if not text:
            return []
        latin = source_language in LATIN_SOURCES or source_language == "en"
        # Gather every hit from both sources, then resolve overlaps + Chinese conflicts.
        raw: list[TermHit] = []

        def gather(table: dict[str, str] | None, surfaces: list[str], origin: str) -> None:
            if not table:
                return
            for surface_key in surfaces:
                chinese = table[surface_key]
                for start, end, matched in locate(text, surface_key, latin=latin):
                    if latin:
                        if not latin_boundary_ok(text, start, end):
                            continue
                        if not any(ch.isupper() for ch in matched):
                            continue
                        if _is_false_positive_latin_hit(text, start, end, matched, source_language):
                            continue
                    elif source_language == "ko":
                        if not korean_boundary_ok(text, start, end):
                            continue
                    elif source_language == "ja":
                        if matched == chinese and matched in _GENERIC_IDENTICAL_KANJI:
                            continue
                    raw.append(TermHit(start, end, matched, chinese, origin=origin))

        gather(self.primary.get(source_language), self.primary_surfaces.get(source_language) or [], JSON_SOURCE)
        gather(self.wiki.get(source_language), self.wiki_surfaces.get(source_language) or [], WIKI_SOURCE)

        # Longest spans first; within a span, sources compete.
        raw.sort(key=lambda hit: (-(hit.end - hit.start), hit.start))
        occupied = [False] * len(text)
        chosen: list[TermHit] = []
        # Group identical spans so JSON and wiki can compete.
        by_span: dict[tuple[int, int], list[TermHit]] = {}
        for hit in raw:
            by_span.setdefault((hit.start, hit.end), []).append(hit)

        for (start, end), group in sorted(by_span.items(), key=lambda item: (-(item[0][1] - item[0][0]), item[0][0])):
            if any(occupied[start:end]):
                continue
            candidates = [
                TermCandidate(chinese=hit.chinese, origin=hit.origin, surface=hit.source) for hit in group
            ]
            winner = pick_best(candidates, source_language=source_language)
            if winner is None:
                continue
            matched_hit = next(
                (
                    hit
                    for hit in group
                    if hit.origin == winner.origin and hit.chinese == winner.chinese
                ),
                group[0],
            )
            chosen.append(
                TermHit(start, end, matched_hit.source, winner.chinese, origin=winner.origin)
            )
            for index in range(start, end):
                occupied[index] = True

        chosen.sort(key=lambda hit: hit.start)
        return chosen

    def protect(self, text: str, source_language: str) -> tuple[str, list[str]]:
        """Replace known terms with 1-indexed `[1]`, `[2]` placeholders. Returns (masked_text, chinese_slots)."""
        hits = self.find(text, source_language)
        if not hits:
            return text, []
        parts: list[str] = []
        slots: list[str] = []
        cursor = 0
        for hit in hits:
            parts.append(text[cursor : hit.start])
            parts.append(BRACKET_PLACEHOLDER.format(len(slots) + 1))
            slots.append(hit.chinese)
            cursor = hit.end
        parts.append(text[cursor:])
        return "".join(parts), slots

    def restore(self, text: str, slots: list[str]) -> str:
        """Put the official Chinese forms back in place of placeholders."""
        if not slots:
            return text

        def replace_gloss(match: re.Match[str]) -> str:
            index = int(match.group(1))
            return slots[index] if index < len(slots) else match.group(0)

        text = _MARIAN_GLOSS.sub(replace_gloss, text)
        for index, chinese in enumerate(slots):
            # Match `[1]`, `[ 1 ]`, `［1］`, `【1】` (and collapse `[1][1]` duplicates from MT).
            one_based = index + 1
            single = rf"[\[［【]\s*{one_based}\s*[\]］】]"
            bracket_re = re.compile(rf"{single}(?:\s*{single})*")
            text = bracket_re.sub(chinese, text)
            for form in placeholder_forms(index):
                if form in ("GO", "G0"):
                    continue
                text = text.replace(form, chinese)
            if len(chinese) >= 2:
                while chinese + chinese in text:
                    text = text.replace(chinese + chinese, chinese)
        # Last resort when Marian ate the brackets on legacy `⟦G0⟧`.
        if "GO" in text and LEGACY_PLACEHOLDER.format(0) not in text and PLACEHOLDER.format(0) not in text:
            text = text.replace("GO", slots[0], 1)
        return text


def normalize_mt_chinese(text: str) -> str:
    """Remove Marian's spurious spaces between Chinese characters."""
    if not any("\u4e00" <= character <= "\u9fff" for character in text):
        return text
    collapsed = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    return re.sub(r"\s{2,}", " ", collapsed).strip()


def append_chinese_phrase(text: str, phrase: str) -> str:
    """Add `phrase` before sentence-ending punctuation when Marian dropped a glossary term."""
    stripped = text.rstrip()
    for end in "。！？!?":
        if stripped.endswith(end):
            body = stripped[:-1].rstrip("，, ")
            if phrase in body:
                return text
            return f"{body}{phrase}{end}"
    if phrase in stripped:
        return text
    return stripped.rstrip("，, ") + phrase


# Marian en-zh phonetic inventions for common place names (official form → junk to strip).
MT_PLACE_JUNK: dict[str, tuple[str, ...]] = {
    "蒙德城": ("孟达施塔特", "孟达斯塔特", "蒙德施塔特", "蒙德斯塔特"),
    "蒙德": ("孟达施塔特", "孟达斯塔特"),
    "璃月港": ("辽湾港", "丽月港"),
    "璃月": ("辽湾",),
}


def _replace_mt_place_junk(text: str, chinese: str) -> str:
    """Strip known Marian phonetic junk, then keep a single official `chinese` form.

    Example: `在所有孟达施塔特蒙德城` → `在所有蒙德城`.
    """
    for junk in MT_PLACE_JUNK.get(chinese, ()):
        text = text.replace(junk, "")
    # Glued duplicate after junk removal / prior append (`蒙德城蒙德城`).
    while chinese + chinese in text:
        text = text.replace(chinese + chinese, chinese)
    return text


def synchronize_translation(
    glossary: TermGlossary,
    source: str,
    translated: str,
    source_language: str,
) -> str:
    """Scrub Marian's phonetic place-name junk with official glossary Chinese.

    Never appends raw terms to the tail of a sentence or runs unbounded wildcards across
    clauses (both corrupt sentences when a term was paraphrased).
    """
    hits = glossary.find(source, source_language)
    if not hits:
        return normalize_mt_chinese(translated)
    text = normalize_mt_chinese(translated)
    for hit in hits:
        ch = hit.chinese
        surface = hit.source
        escaped = re.escape(surface)
        # Always scrub junk even when `ch` already appears as a substring of that junk.
        text = _replace_mt_place_junk(text, ch)
        if ch in text:
            continue
        if re.search(rf"\bin all of\s+{escaped}\b", source, re.IGNORECASE):
            text = re.sub(
                r"在(?:所有)?[\u4e00-\u9fff、·\s]{2,24}(?:港|城)?[。.]?$",
                f"在所有{ch}。",
                text,
                count=1,
            )
            text = re.sub(
                r"在(?:所有)?[\u4e00-\u9fff、·\s]{2,24}(?:港|城)",
                f"在所有{ch}",
                text,
                count=1,
            )
        if re.search(rf"\bwarehouse\s+in\s+{escaped}\b", source, re.IGNORECASE):
            text = re.sub(
                r"在[。\.．\s\u4e00-\u9fff]{0,16}的仓库",
                f"在{ch}有仓库",
                text,
                count=1,
            )
            # After stripping junk like 辽湾港, Marian often leaves bare `在有个仓库`.
            text = re.sub(
                r"在[\u4e00-\u9fff]{0,8}有(?:个)?仓库",
                f"在{ch}有仓库",
                text,
                count=1,
            )
        if re.search(rf"\b(in|at)\s+{escaped}\b", source, re.IGNORECASE) and ch not in text:
            if chinese_endswith_place(ch):
                text = re.sub(r"在[\u4e00-\u9fff]{2,10}(?:港|城)", f"在{ch}", text, count=1)
        if ch not in text:
            text = re.sub(
                r"[\u4e00-\u9fff]{2,6}施塔特[\u4e00-\u9fff·\s]{0,10}",
                ch,
                text,
                count=1,
            )
            if chinese_endswith_place(ch):
                text = re.sub(
                    r"(?:孟达|蒙德|蒙|辽湾|璃月)[\u4e00-\u9fff·\s]{0,12}(?:城|港)",
                    ch,
                    text,
                    count=1,
                )
    return text


def chinese_endswith_place(chinese: str) -> bool:
    return chinese.endswith(("港", "城"))


def embed_chinese_terms(text: str, slots: list[str]) -> str:
    """Swap glossary placeholders for hanzi right before an `*-zh` Marian hop."""
    for index, chinese in enumerate(slots):
        for form in placeholder_forms(index):
            if form in ("GO", "G0", f"G{index}"):
                continue
            text = text.replace(form, chinese)
    return text


def locate(text: str, key: str, *, latin: bool) -> list[tuple[int, int, str]]:
    """All occurrences of `key` in `text`. `key` is already lowercased when latin."""
    found: list[tuple[int, int, str]] = []
    if not key:
        return found
    if not latin:
        start = 0
        while True:
            index = text.find(key, start)
            if index < 0:
                break
            found.append((index, index + len(key), text[index : index + len(key)]))
            start = index + 1
        return found

    lower = text.lower()
    start = 0
    while True:
        index = lower.find(key, start)
        if index < 0:
            break
        end = index + len(key)
        found.append((index, end, text[index:end]))
        start = index + 1
    return found


_GENERIC_IDENTICAL_KANJI = frozenset({"元素", "世界", "時間", "人間", "騎士", "冒険"})
# Romance/Turkish/English elision prefixes (`l'Épine`, `d'Inazuma`, `qu'il`).
_ELISION_PREFIX_RE = re.compile(r"(?:^|\W)[ldLDjJcCnNmMsStT]'$|(?:^|\W)qu'$", re.IGNORECASE)
# Military/polite titles that coincide with Fatui Harbinger "The Captain" (`Kaptan`, `Captain`, ...)
# when immediately followed by a person's capitalized name (`Kaptan Jean`, `Captain Jean`).
_TITLE_WORDS = frozenset({"captain", "kaptan", "kapten", "capitaine", "capitana", "capitão", "hauptmann"})
# Common German/Romance sentence-initial function words that happen to share names with minor NPCs.
_SENTENCE_START_STOPWORDS = frozenset({"nur", "sie", "wir", "ich", "und", "aber", "oder", "wie", "was", "wer"})
_KOREAN_PARTICLES = (
    "에서",
    "으로",
    "에게",
    "한테",
    "께서",
    "단장",
    "이라",
    "에",
    "로",
    "을",
    "를",
    "이",
    "가",
    "은",
    "는",
    "의",
    "과",
    "와",
    "도",
    "만",
    "님",
    "께",
    "야",
    "아",
)


def _is_hangul(ch: str) -> bool:
    return "\uac00" <= ch <= "\ud7a3"


def korean_boundary_ok(text: str, start: int, end: int) -> bool:
    """Allow Hangul nouns standalone or followed by attached Korean particles (`몬드에`, `진 단장님`)."""
    if start > 0 and _is_hangul(text[start - 1]):
        return False
    if end >= len(text) or not _is_hangul(text[end]):
        return True
    rest = text[end:]
    matched_len = end - start
    if matched_len == 1:
        # 1-syllable names (`진` = Jean) only attach to polite honorifics (`님`), never inside `진짜`.
        return rest.startswith(("님", "께")) and (len(rest) == 1 or not _is_hangul(rest[1]))
    for particle in _KOREAN_PARTICLES:
        if rest.startswith(particle):
            after = end + len(particle)
            if after >= len(text) or not _is_hangul(text[after]):
                return True
    return False


def _is_false_positive_latin_hit(
    text: str, start: int, end: int, matched: str, source_language: str
) -> bool:
    lower = matched.lower()
    if lower in {"god", "gods"}:
        # Avoid turning idioms like "Thank God!" (from ko/id pivot) into "谢魔神！".
        return True
    if start == 0 and source_language != "en" and lower in _SENTENCE_START_STOPWORDS:
        return True
    if lower in _TITLE_WORDS:
        # Skip "Kaptan" in "Kaptan Jean" so "Kaptan" stays a title instead of "Il Capitano" (卡皮塔诺).
        tail = text[end:].lstrip()
        if tail and tail[0].isupper():
            return True
    return False


def latin_boundary_ok(text: str, start: int, end: int) -> bool:
    """Reject mid-word hits while allowing French elisions (`l'Épine`) and Turkish/English suffixes (`Mondstadt'a`)."""
    if start > 0:
        prev = text[start - 1]
        if prev.isalnum():
            return False
        if prev in "'’":
            prefix = text[max(0, start - 4) : start].replace("’", "'")
            if not _ELISION_PREFIX_RE.search(prefix):
                return False
    if end < len(text) and text[end].isalnum():
        return False
    # Note: `text[end] in "'’"` (`Mondstadt'a`, `Jean'e`, `Paimon's`) is intentionally allowed!
    return True


def read_entries(path: Path) -> list[dict]:
    """Load a JSON list of term dicts; missing or bad files yield an empty list."""
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        log("terms", f"could not read {path.name}: {error}")
        return []
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        data = data["entries"]
    if not isinstance(data, list):
        log("terms", f"{path.name} is not a list of terms")
        return []
    return [entry for entry in data if isinstance(entry, dict)]


@lru_cache(maxsize=1)
def get_glossary() -> TermGlossary:
    """The process-wide glossary; loaded once on first use."""
    glossary = TermGlossary()
    glossary.load()
    return glossary
