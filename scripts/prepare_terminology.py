#!/usr/bin/env python3
"""Discover and scrape Genshin Impact Wiki names into the local SQLite terms cache.

Bundled `data/genshin_terms.json` is the primary glossary at runtime. This script only fills
the wiki fallback used when a term is missing there:

    uv run python scripts/prepare_terminology.py              # discover + scrape batches
    uv run python scripts/prepare_terminology.py --discover-only
    uv run python scripts/prepare_terminology.py --scrape-only --limit 200
    uv run python scripts/prepare_terminology.py --until-done  # keep scraping until queue empty
    # After a long run, retry pages that 403'd / failed:
    uv run python scripts/prepare_terminology.py --scrape-only --retry-errors --until-done

Uses httpx (async), BeautifulSoup (language tables), the MediaWiki API (NPC categories),
and SQLite (progress + results) under:

    ~/Library/Application Support/GenshinDialogueTranslator/terms/wiki.sqlite
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.paths import BUNDLED_TERMS, TERMS_DIR  # noqa: E402
from src.services.translation.terms import wiki_scraper, wiki_store  # noqa: E402


async def run(args: argparse.Namespace) -> int:
    TERMS_DIR.mkdir(parents=True, exist_ok=True)
    print(f"wiki db: {wiki_store.DB_PATH}")
    print(f"bundled terms: {BUNDLED_TERMS} ({'yes' if BUNDLED_TERMS.is_file() else 'missing'})")

    if not args.scrape_only:
        added = await wiki_scraper.discover_pages()
        print(f"queued {added} new titles")

    if args.retry_errors:
        connection = wiki_store.connect()
        requeued = wiki_store.requeue_failed(connection)
        print(f"requeued {requeued} failed/missing pages as pending")
        print("counts:", wiki_store.counts(connection))
        connection.close()

    if args.discover_only:
        connection = wiki_store.connect()
        print("counts:", wiki_store.counts(connection))
        connection.close()
        return 0

    total_scraped = 0
    total_errors = 0
    while True:
        result = await wiki_scraper.scrape_pending(
            limit=args.limit,
            concurrency=args.concurrency,
        )
        total_scraped += result.get("scraped", 0)
        total_errors += result.get("errors", 0)
        print(
            f"batch scraped={result.get('scraped', 0)} "
            f"errors={result.get('errors', 0)} size={result.get('batch', 0)}"
        )
        connection = wiki_store.connect()
        print("counts:", wiki_store.counts(connection))
        pending = wiki_store.counts(connection).get(wiki_store.STATUS_PENDING, 0)
        connection.close()
        if not args.until_done or pending == 0 or result.get("batch", 0) == 0:
            break

    print(f"done. scraped={total_scraped} errors={total_errors}")
    print("Restart the app so the glossary reloads the wiki cache.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discover-only", action="store_true", help="Only queue MediaWiki categories")
    parser.add_argument("--scrape-only", action="store_true", help="Skip discovery; scrape pending rows")
    parser.add_argument(
        "--retry-errors",
        action="store_true",
        help="Put error/missing rows back on the pending queue, then scrape",
    )
    parser.add_argument("--until-done", action="store_true", help="Repeat scrape batches until queue empty")
    parser.add_argument("--limit", type=int, default=80, help="Pages per scrape batch (default 80)")
    parser.add_argument("--concurrency", type=int, default=6, help="Parallel httpx fetches (default 6)")
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
