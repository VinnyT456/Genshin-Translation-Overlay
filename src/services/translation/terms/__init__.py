"""Genshin terminology used by the offline translator.

`data/genshin_terms.json` and the wiki SQLite cache are queried in parallel; when both hit,
they compete and the better Chinese form wins (wiki preferred for weak MT languages like Russian).
Prepare the wiki cache with `scripts/prepare_terminology.py`.
"""

from src.services.translation.terms.glossary import TermGlossary, get_glossary

__all__ = ["TermGlossary", "get_glossary"]
