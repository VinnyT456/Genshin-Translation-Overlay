"""SQLite cache for Genshin Impact Wiki term scrapes.

Tracks which pages were discovered, which still need scraping, and the multilingual
names extracted from each page's language table. The glossary reads finished rows when
bundled terms have no match; the prepare script (and on-demand lookup) write here.
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from src.paths import TERMS_DIR

DB_PATH = TERMS_DIR / "wiki.sqlite"

# Columns stored per page (official names in each language).
NAME_FIELDS = (
    "en",
    "zhCN",
    "zhTW",
    "ja",
    "ko",
    "de",
    "fr",
    "es",
    "ru",
    "id",
    "vi",
    "th",
    "pt",
    "it",
    "tr",
)

STATUS_PENDING = "pending"
STATUS_DONE = "done"
STATUS_MISSING = "missing"
STATUS_ERROR = "error"


@dataclass(frozen=True)
class WikiTerm:
    """One scraped wiki page turned into glossary fields."""

    title: str
    names: dict[str, str]  # field -> official name
    status: str


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open (and create) the wiki SQLite database."""
    db_path = path or DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    init_schema(connection)
    return connection


def init_schema(connection: sqlite3.Connection) -> None:
    name_cols = ",\n        ".join(f"{field} TEXT" for field in NAME_FIELDS)
    connection.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS pages (
            title TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT '{STATUS_PENDING}',
            {name_cols},
            source TEXT DEFAULT 'wiki',
            error TEXT,
            scraped_at REAL
        );
        CREATE INDEX IF NOT EXISTS pages_status ON pages(status);
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    connection.commit()


def queue_titles(connection: sqlite3.Connection, titles: list[str]) -> int:
    """Insert newly discovered page titles as pending. Returns how many were new."""
    added = 0
    for title in titles:
        title = title.strip()
        if not title:
            continue
        try:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO pages (title, status) VALUES (?, ?)",
                (title, STATUS_PENDING),
            )
            added += cursor.rowcount
        except sqlite3.Error:
            continue
    connection.commit()
    return added


def pending_titles(connection: sqlite3.Connection, limit: int = 100) -> list[str]:
    rows = connection.execute(
        "SELECT title FROM pages WHERE status = ? ORDER BY title LIMIT ?",
        (STATUS_PENDING, limit),
    ).fetchall()
    return [row["title"] for row in rows]


def requeue_failed(connection: sqlite3.Connection) -> int:
    """Move `error` / `missing` rows back to `pending` so a later scrape retries them."""
    cursor = connection.execute(
        """
        UPDATE pages
        SET status = ?, error = NULL
        WHERE status IN (?, ?)
        """,
        (STATUS_PENDING, STATUS_ERROR, STATUS_MISSING),
    )
    connection.commit()
    return cursor.rowcount


def mark_done(connection: sqlite3.Connection, title: str, names: dict[str, str]) -> None:
    fields = [field for field in NAME_FIELDS if names.get(field)]
    assignments = ", ".join(f"{field} = ?" for field in fields)
    values = [names[field] for field in fields]
    if assignments:
        connection.execute(
            f"""
            UPDATE pages
            SET status = ?, error = NULL, scraped_at = ?, {assignments}
            WHERE title = ?
            """,
            [STATUS_DONE, time.time(), *values, title],
        )
    else:
        connection.execute(
            "UPDATE pages SET status = ?, error = ?, scraped_at = ? WHERE title = ?",
            (STATUS_MISSING, "no language names found", time.time(), title),
        )
    connection.commit()


def mark_error(connection: sqlite3.Connection, title: str, error: str) -> None:
    connection.execute(
        "UPDATE pages SET status = ?, error = ?, scraped_at = ? WHERE title = ?",
        (STATUS_ERROR, error[:500], time.time(), title),
    )
    connection.commit()


_OUTER_QUOTES = "\"'«»„“”‘’「」『』"
_NATIVE_PATTERNS: dict[str, re.Pattern[str]] = {
    "zhCN": re.compile(r"[\u4e00-\u9fff·・]"),
    "zhTW": re.compile(r"[\u4e00-\u9fff·・]"),
    "ja": re.compile(r"[\u3040-\u30ff\u31f0-\u31ff\u4e00-\u9fffー・]"),
    "ko": re.compile(r"[\uac00-\ud7a3]"),
    "ru": re.compile(r"[\u0400-\u04ff]"),
    "th": re.compile(r"[\u0e00-\u0e7f]"),
}
# Diacritics that are never standalone 1-letter words in French/Portuguese/Italian.
_GLUE_ALWAYS_DIACRITICS = "çÇãÃõÕñÑäÄöÖüÜßıİğĞşŞêÊâÂîÎôÔûÛëËïÏáÁíÍúÚ"
_GLUE_ALWAYS_RE = re.compile(
    rf"(?<=[A-Za-z\u00c0-\u024f])\s+(?=[{_GLUE_ALWAYS_DIACRITICS}])"
    rf"|(?<=[{_GLUE_ALWAYS_DIACRITICS}])\s+(?=[A-Za-z\u00c0-\u024f])"
)
# For languages without 1-letter accented words (de, es, tr, id, en), glue any non-ASCII Latin span.
_GLUE_ALL_LATIN_RE = re.compile(
    r"(?<=[A-Za-z\u00c0-\u024f])\s+(?=[\u00c0-\u024f])"
    r"|(?<=[\u00c0-\u024f])\s+(?=[A-Za-z\u00c0-\u024f])"
)
# French/Italian/Portuguese word-final `Calamit é` (`<span>é</span>` after a consonant).
_FINAL_ACUTE_E_RE = re.compile(r"(?<=[bcdfghjklmnpqrstvwxzBCDFGHJKLMNPQRSTVWXZ])\s+([éÉ])(?=\s|$)")


def clean_wiki_field(field: str, raw: str | None) -> str:
    """Clean Fandom HTML artifacts: trailing romanizations, split diacritics, and outer quotes."""
    if not raw:
        return ""
    text = " ".join(raw.split()).strip()
    if not text:
        return ""

    if field == "th":
        # Fandom writes Thai cells with romanizations as `" คนพายเรือ " "Khon Phai Ruea"`.
        # Strip a trailing quoted Latin romanization, but NEVER chop unquoted mixed names
        # like `คุณ Arthur` or `เมือง Sumeru` down to bare `คุณ` ("you") / `เมือง` ("city")!
        text = re.sub(r'"\s*"[A-Za-z][^"]*"{0,1}\s*$', "", text).strip(_OUTER_QUOTES + " ")
        if not _NATIVE_PATTERNS["th"].search(text):
            return ""
        # If Latin letters still remain after Thai (e.g. `คุณ Arthur`), keep the whole mixed string.
        return text.strip()

    if field in _NATIVE_PATTERNS:
        pattern = _NATIVE_PATTERNS[field]
        matches = list(pattern.finditer(text))
        if not matches:
            return ""
        # Truncate right after the last native-script character to drop glued Latin romanizations
        # like `'パイモン Paimon'`, `'몬드 Mondeu'`, `'Мондштадт Mondshtadt'`.
        text = text[: matches[-1].end()]
        text = text.strip(_OUTER_QUOTES + " ")
        text = re.sub(r"\s+([,，.。!！?？])", r"\1", text)
        return text.strip()

    if field == "vi":
        # Sino-Vietnamese Han-Nom cells (`'龍脊雪山'`, `'港'`) contain no Latin letters; return ""
        # so `iter_done_entries` can fall back to the English title (`Dragonspine`) used in game.
        if not re.search(r"[A-Za-z\u00c0-\u1ef9]", text):
            return ""

    text = text.strip(_OUTER_QUOTES + " ")
    if field in ("de", "es", "tr", "id", "en"):
        prev = None
        while prev != text:
            prev = text
            text = _GLUE_ALL_LATIN_RE.sub("", text)
    elif field in ("fr", "pt", "it"):
        prev = None
        while prev != text:
            prev = text
            text = _GLUE_ALWAYS_RE.sub("", text)
        text = _FINAL_ACUTE_E_RE.sub(r"\1", text)

    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text.strip(_OUTER_QUOTES + " ")


def lookup_exact(connection: sqlite3.Connection, text: str) -> WikiTerm | None:
    """Find a done row whose English (or title) matches `text` case-insensitively."""
    needle = " ".join(text.split()).strip()
    if not needle:
        return None
    row = connection.execute(
        """
        SELECT * FROM pages
        WHERE status = ?
          AND (
            lower(en) = lower(?)
            OR lower(title) = lower(?)
            OR lower(replace(en, ' ', '')) = lower(replace(?, ' ', ''))
          )
        LIMIT 1
        """,
        (STATUS_DONE, needle, needle, needle),
    ).fetchone()
    if row is None:
        # Also try Chinese / Japanese exact match for reverse lookups.
        row = connection.execute(
            """
            SELECT * FROM pages
            WHERE status = ?
              AND (zhCN = ? OR zhTW = ? OR ja = ?)
            LIMIT 1
            """,
            (STATUS_DONE, needle, needle, needle),
        ).fetchone()
    if row is None:
        return None
    names = {}
    for field in NAME_FIELDS:
        cleaned = clean_wiki_field(field, row[field])
        if cleaned:
            names[field] = cleaned
    if not names.get("en"):
        names["en"] = row["title"]
    return WikiTerm(title=row["title"], names=names, status=row["status"])


def iter_done_entries(connection: sqlite3.Connection) -> list[dict]:
    """All finished pages as glossary-shaped dicts (for bulk index load)."""
    entries: list[dict] = []
    for row in connection.execute("SELECT * FROM pages WHERE status = ?", (STATUS_DONE,)):
        if not row["zhCN"] and not row["zhTW"]:
            continue
        entry = {}
        for field in NAME_FIELDS:
            cleaned = clean_wiki_field(field, row[field])
            if cleaned:
                entry[field] = cleaned
        entry["id"] = f"wiki-{row['title']}".lower().replace(" ", "-")
        entry["en"] = entry.get("en") or row["title"]
        if "vi" not in entry and row["vi"]:
            entry["vi"] = entry["en"]
        if "zhCN" not in entry and entry.get("zhTW"):
            entry["zhCN"] = entry["zhTW"]
        if entry.get("zhCN"):
            entries.append(entry)
    return entries


def counts(connection: sqlite3.Connection) -> dict[str, int]:
    rows = connection.execute(
        "SELECT status, COUNT(*) AS n FROM pages GROUP BY status"
    ).fetchall()
    return {row["status"]: row["n"] for row in rows}
