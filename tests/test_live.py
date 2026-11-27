"""OCR text becomes a real annotated line: segmentation, pinyin, dictionary, no demo data."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.services.lexicon import Lexicon, numbered_to_tones  # noqa: E402
from src.services.ocr_dialogue import dialogue_from_ocr, idle_dialogue  # noqa: E402


def test_cedict_pinyin_to_tone_marks():
    assert numbered_to_tones("lu:3 xing2 zhe3") == "l\u01dax\u00edngzh\u011b"
    assert numbered_to_tones("hao3") == "h\u01ceo"
    assert numbered_to_tones("lai2 dao4") == "l\u00e1id\u00e0o"
    assert numbered_to_tones("ma5") == "ma"


def lexicon() -> Lexicon:
    lex = Lexicon()
    lex.cedict = {
        "欢迎": ("huānyíng", ["to welcome"]),
        "来到": ("láidào", ["to arrive", "to come"]),
    }
    return lex


def test_ocr_line_is_segmented_and_annotated():
    line = dialogue_from_ocr("派蒙", "欢迎来到蒙德！", lexicon())
    assert not line.is_demo
    assert [t.text for t in line.tokens] == ["欢迎", "来到", "蒙德", "！"]
    assert line.tokens[0].pronunciation == "huānyíng"
    assert line.tokens[2].pronunciation == "méngdé"
    assert line.tokens[3].pronunciation is None
    assert [v.surface for v in line.vocabulary] == ["欢迎", "来到"]
    assert line.translation_literal == "to welcome to arrive"


def test_unknown_words_stay_plain_and_unclickable():
    line = dialogue_from_ocr("", "嗯嗯", lexicon())
    assert all(t.vocab_key is None for t in line.tokens)
    assert line.speaker.name_original == ""


def test_idle_dialogue_is_empty():
    idle = idle_dialogue()
    assert not idle.tokens and not idle.full_original and not idle.is_demo


def test_speaker_title_is_dropped_and_only_the_name_kept():
    line = dialogue_from_ocr("布兰琪 「蒙德百货」售货员", "您好~我们的货物~", lexicon())
    assert line.speaker.name_original == "布兰琪"
    assert "~" in [t.text for t in line.tokens]


def test_speaker_title_without_a_space_is_dropped_too():
    line = dialogue_from_ocr("布兰琪「蒙德百货」售货员", "您好", lexicon())
    assert line.speaker.name_original == "布兰琪"


def test_enumeration_comma_cuts_a_chinese_title():
    line = dialogue_from_ocr("商家、商船总公司一般货物", "您好", lexicon())
    assert line.speaker.name_original == "商家"


def test_english_comma_cuts_a_shop_role():
    line = dialogue_from_ocr("Blanche, Mondstadt General Goods", "Hello", lexicon(), language="en")
    assert line.speaker.name_original == "Blanche"
