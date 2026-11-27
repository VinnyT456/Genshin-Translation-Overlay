"""Scrape official names from the Genshin Impact Wiki (Fandom).

Flow:
    1. MediaWiki API lists NPC (and related) category members → queued in SQLite
    2. httpx fetches each page HTML asynchronously
    3. BeautifulSoup pulls the "Other Languages" / language table
    4. Results are stored in SQLite for the glossary's genshin_terms → wiki fallback

On-demand: `fetch_term(title)` can scrape one page, but translation never calls it; it is only
for the prepare script / manual use. Unknown names are translated by Marian instead.
"""

from __future__ import annotations

import asyncio
import re
from typing import Iterable
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from src.log import log
from src.services.translation.terms import wiki_store

WIKI_ORIGIN = "https://genshin-impact.fandom.com"
API_URL = f"{WIKI_ORIGIN}/api.php"
USER_AGENT = "GenshinDialogueTranslator/0.1 (terminology; local offline HUD)"

# Categories that hold speakable proper nouns.
DEFAULT_CATEGORIES = (
    "Category:NPCs",
    "Category:Characters",
    "Category:Locations",
    "Category:Weapons",
    "Category:Artifacts",
    "Category:Enemies",
    "Category:Food",
    "Category:Items",
)

# Header cell text (lowercase) → glossary field.
LANG_HEADERS = {
    "english": "en",
    "en": "en",
    "chinese": "zhCN",
    "chinese (simplified)": "zhCN",
    "simplified chinese": "zhCN",
    "chinese (traditional)": "zhTW",
    "traditional chinese": "zhTW",
    "japanese": "ja",
    "korean": "ko",
    "german": "de",
    "french": "fr",
    "spanish": "es",
    "russian": "ru",
    "indonesian": "id",
    "vietnamese": "vi",
    "thai": "th",
    "portuguese": "pt",
    "italian": "it",
    "turkish": "tr",
}

# Strip voice-actor parentheticals and ref markers from a name cell.
CLEAN_NAME = re.compile(r"\[\d+\]|\([^)]*\)|（[^）]*）")
WHITESPACE = re.compile(r"\s+")


def client(**kwargs) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        timeout=httpx.Timeout(30.0),
        follow_redirects=True,
        **kwargs,
    )


async def api_get(http: httpx.AsyncClient, params: dict) -> dict:
    params = {**params, "format": "json"}
    response = await http.get(API_URL, params=params)
    response.raise_for_status()
    return response.json()


async def discover_category(http: httpx.AsyncClient, category: str) -> list[str]:
    """All main-namespace page titles in a wiki category (MediaWiki API)."""
    titles: list[str] = []
    cont: str | None = None
    while True:
        params = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": category,
            "cmtype": "page",
            "cmlimit": "500",
            "cmnamespace": "0",
        }
        if cont:
            params["cmcontinue"] = cont
        data = await api_get(http, params)
        for member in data.get("query", {}).get("categorymembers", []):
            title = member.get("title") or ""
            if title and ":" not in title:  # skip Talk: etc. already filtered by ns
                titles.append(title)
        cont = data.get("continue", {}).get("cmcontinue")
        if not cont:
            break
        await asyncio.sleep(0.2)
    return titles


async def discover_pages(
    categories: Iterable[str] = DEFAULT_CATEGORIES,
    db_path=None,
) -> int:
    """Queue every page in the given categories into SQLite. Returns new title count."""
    connection = wiki_store.connect(db_path)
    added = 0
    async with client() as http:
        for category in categories:
            log("wiki", f"discovering {category}")
            try:
                titles = await discover_category(http, category)
            except httpx.HTTPError as error:
                log("wiki", f"discover failed for {category}: {error}")
                continue
            added += wiki_store.queue_titles(connection, titles)
            log("wiki", f"{category}: {len(titles)} pages")
    connection.close()
    return added


def parse_language_table(html: str) -> dict[str, str]:
    """Pull official names from a page's language / Other Languages table."""
    soup = BeautifulSoup(html, "html.parser")
    names: dict[str, str] = {}

    # Prefer sections clearly about other languages / official names.
    candidate_tables = []
    for heading in soup.find_all(["h2", "h3", "h4"]):
        label = heading.get_text(" ", strip=True).lower()
        if "other language" in label or "official name" in label or label == "languages":
            sibling = heading.find_next(["table", "div"])
            if sibling:
                candidate_tables.extend(sibling.find_all("table") if sibling.name == "div" else [sibling])
    if not candidate_tables:
        candidate_tables = soup.find_all("table", class_=re.compile(r"wikitable|article-table"))

    for table in candidate_tables:
        parsed = names_from_table(table)
        # Keep the richest table (most language columns filled).
        if len(parsed) > len(names):
            names = parsed
        if "zhCN" in names and "en" in names:
            break
    return names


def names_from_table(table) -> dict[str, str]:
    """Interpret one wikitable as either row-per-language or column-per-language."""
    rows = table.find_all("tr")
    if not rows:
        return {}

    # --- column headers: Name | English | Chinese | Japanese | ...
    header_cells = rows[0].find_all(["th", "td"])
    headers = [cell.get_text(" ", strip=True).lower() for cell in header_cells]
    header_fields = [LANG_HEADERS.get(h) for h in headers]
    if sum(1 for field in header_fields if field) >= 2:
        names: dict[str, str] = {}
        for row in rows[1:]:
            cells = row.find_all(["td", "th"])
            for field, cell in zip(header_fields, cells):
                if not field:
                    continue
                value = clean_name_cell(cell, field)
                if value and field not in names:
                    names[field] = value
            # First data row is usually enough for a voice-actor style table with one NPC;
            # for multi-row NPC lists, the "Name" column is English and Chinese is another.
            if "en" not in names and header_fields and cells:
                # Column 0 often the English page name when header is Name.
                if headers[0] in {"name", "npc", "character"}:
                    english = clean_name_cell(cells[0], "en")
                    if english:
                        names.setdefault("en", english)
        return normalize_chinese(names)

    # --- row per language: | English || Blanche | / | Chinese || 布兰琪 |
    names = {}
    for row in rows:
        cells = row.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        label = cells[0].get_text(" ", strip=True).lower()
        field = LANG_HEADERS.get(label)
        if not field:
            continue
        value = clean_name_cell(cells[1], field)
        if value:
            names[field] = value
    return normalize_chinese(names)


def clean_name_cell(cell, field: str = "en") -> str:
    """Visible text of a table cell, without refs / ruby noise or split diacritic spans."""
    for bad in cell.find_all(["sup", "style", "script", "rt", "rp"]):
        bad.decompose()
    for br in cell.find_all("br"):
        br.replace_with(" ")
    text = cell.get_text("", strip=True)
    text = CLEAN_NAME.sub("", text)
    text = WHITESPACE.sub(" ", text).strip()
    if field in ("zhCN", "zhTW") and re.search(r"[\u4e00-\u9fff]", text):
        cjk = "".join(re.findall(r"[\u4e00-\u9fff·・]+", text))
        if cjk:
            return cjk
    return wiki_store.clean_wiki_field(field, text)


def normalize_chinese(names: dict[str, str]) -> dict[str, str]:
    """If only one Chinese form exists, mirror it into zhCN."""
    if "zhCN" not in names and "zhTW" in names:
        names["zhCN"] = names["zhTW"]
    return names


async def fetch_page_html(http: httpx.AsyncClient, title: str) -> str:
    # action=render is lighter; fall back to the normal page if needed.
    url = f"{WIKI_ORIGIN}/wiki/{quote(title.replace(' ', '_'), safe='/:()')}"
    response = await http.get(url, params={"action": "render"})
    if response.status_code == 404:
        response = await http.get(url)
    response.raise_for_status()
    return response.text


async def scrape_title(http: httpx.AsyncClient, title: str) -> dict[str, str]:
    html = await fetch_page_html(http, title)
    names = parse_language_table(html)
    names.setdefault("en", title)
    return names


async def scrape_pending(
    *,
    limit: int = 50,
    concurrency: int = 6,
    db_path=None,
) -> dict[str, int]:
    """Scrape a batch of pending pages into SQLite."""
    connection = wiki_store.connect(db_path)
    titles = wiki_store.pending_titles(connection, limit=limit)
    if not titles:
        connection.close()
        return {"scraped": 0, "errors": 0}

    sem = asyncio.Semaphore(concurrency)
    scraped = 0
    errors = 0

    async with client() as http:

        async def one(title: str) -> None:
            nonlocal scraped, errors
            async with sem:
                try:
                    names = await scrape_title(http, title)
                    wiki_store.mark_done(connection, title, names)
                    scraped += 1
                except Exception as error:  # network / parse — keep going
                    wiki_store.mark_error(connection, title, str(error))
                    errors += 1
                await asyncio.sleep(0.15)

        await asyncio.gather(*(one(title) for title in titles))

    connection.close()
    return {"scraped": scraped, "errors": errors, "batch": len(titles)}


async def fetch_term(title: str, *, db_path=None) -> wiki_store.WikiTerm | None:
    """On-demand: scrape one title, store it, return the term (or None)."""
    connection = wiki_store.connect(db_path)
    wiki_store.queue_titles(connection, [title])
    cached = wiki_store.lookup_exact(connection, title)
    if cached is not None:
        connection.close()
        return cached
    try:
        async with client() as http:
            names = await scrape_title(http, title)
        wiki_store.mark_done(connection, title, names)
        term = wiki_store.lookup_exact(connection, title)
        connection.close()
        return term
    except Exception as error:
        wiki_store.mark_error(connection, title, str(error))
        connection.close()
        log("wiki", f"on-demand scrape failed for {title!r}: {error}")
        return None


def fetch_term_sync(title: str, *, db_path=None) -> wiki_store.WikiTerm | None:
    """Blocking wrapper for the translation worker thread."""
    return asyncio.run(fetch_term(title, db_path=db_path))
