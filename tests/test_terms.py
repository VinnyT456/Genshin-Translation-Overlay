"""Genshin terminology: genshin_terms.json first, wiki SQLite / scrape on miss."""

from __future__ import annotations

from bs4 import BeautifulSoup

from src.paths import BUNDLED_TERMS
from src.services.translation.terms import wiki_store
from src.services.translation.terms.glossary import TermGlossary, get_glossary
from src.services.translation.terms.wiki_scraper import names_from_table, parse_language_table
from src.services.translation.service import TranslationService

from tests.test_translation import FakeEngine, FakeTokenizer


def test_bundled_terms_file_exists():
    assert BUNDLED_TERMS.is_file(), f"missing {BUNDLED_TERMS}"


def test_bundled_data_maps_blanche_and_mondstadt():
    glossary = get_glossary()
    assert glossary.lookup("Blanche", "en") == "布兰琪"
    assert glossary.lookup("blanche", "en") == "布兰琪"
    # JSON says 蒙德, wiki often 蒙德城 — competition picks the better official form.
    mondstadt = glossary.lookup("Mondstadt", "en")
    assert mondstadt and mondstadt.startswith("蒙德")
    ja = glossary.lookup("モンド", "ja")
    assert ja and ja.startswith("蒙德")


def test_restore_fixes_marian_go_corruption():
    from src.services.translation.terms.glossary import LEGACY_PLACEHOLDER, TermGlossary

    glossary = TermGlossary(wiki_fetch=False)
    assert glossary.restore("We have a warehouse in GO.", ["璃月港"]) == "We have a warehouse in 璃月港."
    masked = f"We go to {LEGACY_PLACEHOLDER.format(0)}."
    assert glossary.restore(masked, ["蒙德城"]) == "We go to 蒙德城."


def test_synchronize_fixes_mondstadt_in_all_of():
    from src.services.translation.terms import get_glossary
    from src.services.translation.terms.glossary import synchronize_translation

    glossary = get_glossary()
    source = "We take pride in having the largest catalog of items and the fastest shipping in all of Mondstadt."
    bad = "我们感到自豪的是，我们拥有了最大的物品目录和最快速的航运在所有孟达施塔特蒙德城。"
    fixed = synchronize_translation(glossary, source, bad, "en")
    assert "蒙德" in fixed
    assert "施塔特" not in fixed


def test_normalize_mt_chinese_strips_spurious_spaces():
    from src.services.translation.terms.glossary import normalize_mt_chinese

    assert normalize_mt_chinese("我们的店 也许 很小") == "我们的店也许很小"


def test_synchronize_fixes_marian_place_name():
    from src.services.translation.terms.glossary import TermGlossary, synchronize_translation

    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_surface(glossary.primary, "en", "Liyue Harbor", "璃月港", latin=True)
    glossary.rebuild_surfaces()
    source = "Our shop may be small, but we do have a warehouse in Liyue Harbor."
    bad = "我们的店也许很小但我们在辽湾港有个仓库"
    fixed = synchronize_translation(glossary, source, bad, "en")
    assert "璃月港" in fixed
    assert "辽湾港" not in fixed


def test_synchronize_strips_phonetic_junk_glued_to_official_name():
    from src.services.translation.terms.glossary import TermGlossary, synchronize_translation

    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_surface(glossary.primary, "en", "Mondstadt", "蒙德城", latin=True)
    glossary.rebuild_surfaces()
    source = "fastest shipping in all of Mondstadt."
    # Marian invents 孟达施塔特 then sync previously appended 蒙德城 → glued junk.
    bad = "最快的航运在所有孟达施塔特蒙德城。"
    fixed = synchronize_translation(glossary, source, bad, "en")
    assert "蒙德城" in fixed
    assert "孟达" not in fixed
    assert "施塔特" not in fixed


def test_embed_chinese_terms_before_zh_hop():
    from src.services.translation.terms.glossary import PLACEHOLDER, embed_chinese_terms

    masked = f"Warehouse in {PLACEHOLDER.format(0)}."
    assert embed_chinese_terms(masked, ["璃月港"]) == "Warehouse in 璃月港."


def test_protect_replaces_longest_term_first():
    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_surface(glossary.primary, "en", "Mondstadt", "蒙德", latin=True)
    glossary.add_surface(glossary.primary, "en", "Mondstadt General Goods", "蒙德百货", latin=True)
    glossary.rebuild_surfaces()

    masked, slots = glossary.protect("Welcome to Mondstadt General Goods in Mondstadt", "en")
    assert slots == ["蒙德百货", "蒙德"]
    assert "Mondstadt" not in masked
    assert glossary.restore(masked, slots) == "Welcome to 蒙德百货 in 蒙德"


def test_json_and_wiki_compete_and_agree():
    from src.services.translation.terms.glossary import TermCandidate, pick_best

    winner = pick_best(
        [
            TermCandidate("派蒙", "json", "Paimon"),
            TermCandidate("派蒙", "wiki", "Paimon"),
        ],
        source_language="en",
    )
    assert winner is not None and winner.chinese == "派蒙"


def test_wiki_wins_over_bad_json_for_russian():
    from src.services.translation.terms.glossary import TermCandidate, pick_best

    # Community JSON sometimes carries a worse Chinese form; wiki official table should win for RU.
    winner = pick_best(
        [
            TermCandidate("派蒙恩", "json", "Паймон"),
            TermCandidate("派蒙", "wiki", "Паймон"),
        ],
        source_language="ru",
    )
    assert winner is not None and winner.chinese == "派蒙" and winner.origin == "wiki"


def test_only_one_source_still_works():
    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_surface(glossary.primary, "en", "StrangeNpc", "奇异NPC", latin=True)
    glossary.rebuild_surfaces()
    assert glossary.lookup("StrangeNpc", "en") == "奇异NPC"

    glossary2 = TermGlossary(wiki_fetch=False)
    glossary2.add_surface(glossary2.wiki, "en", "Blanche", "布兰琪", latin=True)
    glossary2.rebuild_surfaces()
    assert glossary2.lookup("Blanche", "en") == "布兰琪"


def test_parse_other_languages_table():
    html = """
    <h2>Other Languages</h2>
    <table class="wikitable">
      <tr><th>Language</th><th>Official Name</th></tr>
      <tr><td>English</td><td>Blanche</td></tr>
      <tr><td>Chinese</td><td>布兰琪 Bránqí</td></tr>
      <tr><td>Japanese</td><td>ブランシュ</td></tr>
    </table>
    """
    names = parse_language_table(html)
    assert names["en"] == "Blanche"
    assert names["zhCN"] == "布兰琪"
    assert names["ja"] == "ブランシュ"


def test_column_style_language_table():
    html = """
    <table class="wikitable">
      <tr><th>Name</th><th>English</th><th>Chinese</th><th>Japanese</th></tr>
      <tr><td>Blanche</td><td></td><td>布兰琪</td><td>ブランシュ</td></tr>
    </table>
    """
    soup = BeautifulSoup(html, "html.parser")
    names = names_from_table(soup.find("table"))
    assert names["zhCN"] == "布兰琪"


def test_translation_service_applies_glossary():
    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_surface(glossary.primary, "en", "Paimon", "派蒙", latin=True)
    glossary.rebuild_surfaces()
    service = TranslationService(engine=FakeEngine(), tokenizer=FakeTokenizer(), glossary=glossary)
    assert service.translate("Paimon", "en") == "派蒙"
    assert "派蒙" in service.translate("Hello Paimon", "en")


def test_lowercase_english_words_do_not_match_npc_names_mid_sentence():
    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_surface(glossary.primary, "en", "Will", "小威", latin=True)
    glossary.add_surface(glossary.primary, "en", "Jean", "琴", latin=True)
    glossary.rebuild_surfaces()
    # Whole-string speaker lookup stays case-insensitive.
    assert glossary.lookup("will", "en") == "小威"
    # In-sentence matching ignores lowercase "will" while keeping capitalized "Jean".
    hits = glossary.find("She will be very happy to see Captain Jean.", "en")
    assert [(h.source, h.chinese) for h in hits] == [("Jean", "琴")]


def test_slash_separated_chinese_entry_keeps_primary_name():
    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_entry({"en": "the Seven", "zhCN": "七神 / 尘世七执政"}, into=glossary.primary)
    glossary.rebuild_surfaces()
    assert glossary.lookup("the Seven", "en") == "七神"


def test_clean_wiki_field_repairs_all_multilingual_artifacts():
    from src.services.translation.terms.wiki_store import clean_wiki_field

    assert clean_wiki_field("ja", "パイモン Paimon") == "パイモン"
    assert clean_wiki_field("ko", "몬드 Mondeu") == "몬드"
    assert clean_wiki_field("ko", "滿足") == ""  # Hanja-only cell dropped
    assert clean_wiki_field("ru", '«Хороший охотник» "Khoroshiy okhotnik"') == "Хороший охотник"
    assert clean_wiki_field("th", '" คนพายเรือ " "Khon Phai Ruea"') == "คนพายเรือ"
    assert clean_wiki_field("th", "คุณ Arthur") == "คุณ Arthur"  # mixed name kept whole
    assert clean_wiki_field("de", "„ Hirschj ä ger “") == "Hirschjäger"
    assert clean_wiki_field("es", "Espinadrag ó n") == "Espinadragón"
    assert clean_wiki_field("pt", "Salada Saud á vel") == "Salada Saudável"
    assert clean_wiki_field("fr", "« B ê te à la fourrure »") == "Bête à la fourrure"
    assert clean_wiki_field("tr", "Avc ı n ı n Yeri") == "Avcının Yeri"
    assert clean_wiki_field("vi", "龍脊雪山") == ""  # Sino-Vietnamese Han-Nom dropped


def test_multilingual_boundaries_french_turkish_korean():
    glossary = TermGlossary(wiki_fetch=False)
    glossary.add_surface(glossary.wiki, "fr", "Épine du Dragon", "龙脊雪山", latin=True)
    glossary.add_surface(glossary.wiki, "tr", "Mondstadt", "蒙德城", latin=True)
    glossary.add_surface(glossary.wiki, "tr", "Kaptan", "卡皮塔诺", latin=True)
    glossary.add_surface(glossary.wiki, "tr", "Jean", "琴", latin=True)
    glossary.add_surface(glossary.wiki, "ko", "몬드", "蒙德", latin=False)
    glossary.add_surface(glossary.wiki, "ko", "드래곤 스파인", "龙脊雪山", latin=False)
    glossary.rebuild_surfaces()

    fr_hits = glossary.find("Sais-tu comment aller à l'Épine du Dragon ?", "fr")
    assert [(h.source, h.chinese) for h in fr_hits] == [("Épine du Dragon", "龙脊雪山")]

    tr_hits = glossary.find("Mondstadt'a hoş geldin! Kaptan Jean'e rapor ver.", "tr")
    assert [(h.source, h.chinese) for h in tr_hits] == [("Mondstadt", "蒙德城"), ("Jean", "琴")]

    ko_hits = glossary.find("몬드에 오신 것을 환영합니다! 드래곤스파인으로 가세요.", "ko")
    assert [(h.source, h.chinese) for h in ko_hits] == [("몬드", "蒙德"), ("드래곤스파인", "龙脊雪山")]
