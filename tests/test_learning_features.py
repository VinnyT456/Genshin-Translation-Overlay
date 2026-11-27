"""Journal and flashcards, grammar notes, speech, and the game-language catalogue."""

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from src.capture import languages  # noqa: E402
from src.models.dialogue import VocabCategory, VocabularyEntry  # noqa: E402
from src.services import speech  # noqa: E402
from src.services.grammar import MAX_NOTES, find_grammar  # noqa: E402
from src.services.journal import BOX_DAYS, Journal, blank_out  # noqa: E402
from src.services.lexicon import Lexicon  # noqa: E402
from src.services.ocr_dialogue import dialogue_from_ocr  # noqa: E402

TODAY = date(2026, 3, 1)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def journal(app, tmp_path):
    return Journal(tmp_path / "journal.json")


def entry(surface="蒙德", meaning="Mondstadt", category=VocabCategory.LOCATION):
    return VocabularyEntry(surface=surface, pronunciation="méng dé", meaning=meaning, category=category)


def line(text, vocabulary):
    """A live line carrying the given dictionary words."""
    spoken = dialogue_from_ocr("派蒙", text, Lexicon())
    return spoken.model_copy(update={"vocabulary": vocabulary, "full_original": text})


# ----- journal -----


def test_words_met_in_a_line_are_recorded_once_per_line(journal):
    spoken = line("欢迎来到蒙德", [entry()])
    journal.record_line(spoken, TODAY)
    journal.record_line(spoken, TODAY)  # the same line shown again is not a second meeting
    word = journal.entries["蒙德"]
    assert word.encounters == 1 and word.first_seen == "2026-03-01" and not word.saved
    journal.record_line(line("蒙德很美", [entry()]), TODAY)
    assert journal.entries["蒙德"].encounters == 2
    assert journal.entries["蒙德"].examples == ["蒙德很美", "欢迎来到蒙德"]  # newest first


def test_demo_lines_are_never_recorded(journal):
    demo = line("欢迎来到蒙德", [entry()]).model_copy(update={"is_demo": True})
    journal.record_line(demo, TODAY)
    assert journal.entries == {}


def test_saving_a_word_makes_it_a_card_due_today(journal):
    journal.save_word(entry(), "欢迎来到蒙德", TODAY)
    assert journal.is_saved("蒙德")
    assert journal.counts(TODAY) == (1, 1, 1)
    assert [card.word.surface for card in journal.due_cards(TODAY)] == ["蒙德"]


def test_unsaving_keeps_the_word_but_removes_the_card(journal):
    journal.save_word(entry(), "", TODAY)
    journal.unsave_word("蒙德")
    assert not journal.is_saved("蒙德") and "蒙德" in journal.entries
    assert journal.due_cards(TODAY) == []
    journal.set_saved("蒙德", True, TODAY)  # the star in the journal brings it back
    assert journal.is_saved("蒙德") and len(journal.due_cards(TODAY)) == 1


def test_unseen_words_never_become_cards(journal):
    journal.record_line(line("欢迎来到蒙德", [entry()]), TODAY)
    assert journal.due_cards(TODAY) == []  # met, but not saved


def test_remembering_moves_a_card_up_the_boxes_and_forgetting_resets_it(journal):
    journal.save_word(entry(), "", TODAY)
    journal.grade("蒙德", True, TODAY)
    word = journal.entries["蒙德"]
    assert word.box == 1 and word.due == (TODAY + timedelta(days=BOX_DAYS[1])).isoformat()
    assert journal.due_cards(TODAY) == []  # not due again until tomorrow
    assert len(journal.due_cards(TODAY + timedelta(days=1))) == 1
    for _ in range(10):
        journal.grade("蒙德", True, TODAY)
    assert word.box == len(BOX_DAYS) - 1  # the top box is the ceiling
    journal.grade("蒙德", False, TODAY)
    assert word.box == 0 and word.due == TODAY.isoformat()  # forgotten: due again at once


def test_cloze_card_blanks_the_word_in_a_real_sentence(journal):
    journal.save_word(entry(), "欢迎来到蒙德", TODAY)
    card = journal.due_cards(TODAY)[0]
    assert card.has_sentence and card.sentence == "欢迎来到蒙德" and card.front == "欢迎来到＿＿"
    assert blank_out("蒙德的蒙德", "蒙德") == "＿＿的蒙德"  # only the first occurrence


def test_a_word_without_a_sentence_is_shown_by_its_meaning(journal):
    journal.save_word(entry(), "", TODAY)
    card = journal.due_cards(TODAY)[0]
    assert not card.has_sentence and card.front == "Mondstadt"


def test_long_sentences_are_not_kept_as_examples(journal):
    journal.save_word(entry(), "蒙德" + "很" * 80, TODAY)
    assert journal.entries["蒙德"].examples == []


def test_the_journal_survives_a_restart(app, tmp_path):
    path = tmp_path / "journal.json"
    first = Journal(path)
    first.save_word(entry(), "欢迎来到蒙德", TODAY)
    first.grade("蒙德", True, TODAY)
    again = Journal(path)
    word = again.entries["蒙德"]
    assert word.saved and word.box == 1 and word.examples == ["欢迎来到蒙德"] and word.reviews == 1


def test_a_damaged_journal_file_does_not_stop_the_app(app, tmp_path):
    path = tmp_path / "journal.json"
    path.write_text("{ not json", encoding="utf-8")
    assert Journal(path).entries == {}
    path.write_text('{"words": [{"surface": "好", "bogus": 1}, {"nonsense": true}]}', encoding="utf-8")
    assert list(Journal(path).entries) == ["好"]  # the good entry is kept, the broken one skipped


def test_search_matches_hanzi_pinyin_and_meaning(journal):
    journal.save_word(entry(), "", TODAY)
    journal.save_word(entry("风神", "Anemo archon"), "", TODAY)
    assert [word.surface for word in journal.words(search="mond")] == ["蒙德"]
    assert [word.surface for word in journal.words(search="风")] == ["风神"]
    assert len(journal.words(search="MÉNG")) == 2
    assert journal.words(search="nothing like this") == []


def test_changes_are_announced(journal):
    seen = []
    journal.changed.connect(lambda: seen.append(1))
    journal.save_word(entry(), "", TODAY)
    journal.grade("蒙德", True, TODAY)
    assert len(seen) == 2


# ----- grammar -----


@pytest.mark.parametrize(
    "sentence, pattern",
    [
        ("因为下雨，所以我没去。", "因为…所以…"),
        ("虽然很累，但是很开心。", "虽然…但是…"),
        ("请把门关上。", "把 + object + verb"),
        ("我的钱包被偷了。", "被 (passive)"),
        ("我是昨天来的。", "是…的"),
        ("你是旅行者吗？", "…吗？"),
    ],
)
def test_grammar_patterns_are_found(sentence, pattern):
    assert pattern in [note.pattern for note in find_grammar(sentence)]


def test_shi_de_needs_the_de_at_the_end():
    assert "是…的" not in [note.pattern for note in find_grammar("他是我的朋友吧")]


def test_grammar_notes_are_capped_and_empty_for_plain_text():
    assert len(find_grammar("因为我想去，所以我已经把它吃了吗")) <= MAX_NOTES
    assert find_grammar("Hello") == []
    note = find_grammar("因为下雨，所以我没去。")[0]
    assert note.meaning and note.explanation and note.examples


# ----- speech -----


def test_ocr_clutter_is_cleaned_before_speaking():
    assert speech.speakable("你  好……  再见~") == "你 好， 再见"
    assert speech.speakable("   ") == ""


def test_settings_percent_maps_to_model_speed():
    assert speech.speed_from_percent(100) == 1.0
    assert speech.speed_from_percent(90) == 0.9
    assert speech.word_speed_from_percent(100) == 0.9
    assert speech.speed_from_percent(10) == 0.5  # floor
    assert speech.speed_from_percent(200) == 1.5  # ceiling


def test_cached_audio_is_keyed_by_text_and_speed():
    assert speech.cache_path("你好", 0.9) == speech.cache_path("你好", 0.9)
    assert speech.cache_path("你好", 0.9) != speech.cache_path("你好", 0.8)
    assert speech.cache_path("你好", 0.9) != speech.cache_path("再见", 0.9)


class FakeSpeech(speech.Speech):
    """Speech with the model, the player and the thread replaced, so nothing makes a sound."""

    def __init__(self, tmp_path, fail=False):
        super().__init__()
        self.tmp_path = tmp_path
        self.fail = fail
        self.generated, self.played = [], []
        self.states = []
        self.state_changed.connect(lambda state, detail: self.states.append(state))

    def ensure_model(self, request):
        pass

    def generate(self, path, text, speed):
        if self.fail:
            raise RuntimeError("model damaged")
        self.generated.append(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"wav")

    def play(self, request, path):
        self.played.append(path)
        self.set_state(speech.PLAYING)
        self.set_state(speech.IDLE)


@pytest.fixture
def fake_speech(app, tmp_path, monkeypatch):
    monkeypatch.setattr(speech, "AUDIO_CACHE_DIR", tmp_path / "audio")
    return FakeSpeech(tmp_path)


def test_speaking_generates_once_then_replays_from_the_cache(fake_speech):
    fake_speech.request += 1
    fake_speech.run(fake_speech.request, "你好", 0.9)
    fake_speech.run(fake_speech.request, "你好", 0.9)
    assert fake_speech.generated == ["你好"] and len(fake_speech.played) == 2
    assert fake_speech.states[:3] == [speech.GENERATING, speech.PLAYING, speech.IDLE]


def test_a_newer_request_cancels_the_older_one(fake_speech):
    old = fake_speech.request + 1
    fake_speech.request = old
    fake_speech.request += 1  # the user clicked again before the first finished
    fake_speech.run(old, "你好", 0.9)
    assert fake_speech.played == []


def test_a_speech_error_is_reported_not_raised(app, tmp_path, monkeypatch):
    monkeypatch.setattr(speech, "AUDIO_CACHE_DIR", tmp_path / "audio")
    broken = FakeSpeech(tmp_path, fail=True)
    broken.request += 1
    broken.run(broken.request, "你好", 0.9)
    assert broken.state == speech.FAILED and not broken.is_active()


def test_stopping_silences_and_goes_idle(fake_speech):
    fake_speech.set_state(speech.PLAYING)
    fake_speech.stop()
    assert fake_speech.state == speech.IDLE


# ----- game languages -----


def test_there_are_fourteen_languages_and_four_ocr_models():
    assert len(languages.LANGUAGES) == len(languages.OCR_MODELS) == 14
    assert set(languages.BY_CODE) == set(languages.OCR_MODELS)
    assert len(set(languages.OCR_MODELS.values())) == 4


@pytest.mark.parametrize(
    "code, model",
    [
        ("zh-Hans", "PP-OCRv6_small_rec"),
        ("zh-Hant", "PP-OCRv6_small_rec"),
        ("ja", "PP-OCRv6_small_rec"),
        ("en", "PP-OCRv6_small_rec"),
        ("ko", "korean_PP-OCRv5_mobile_rec"),
        ("ru", "eslav_PP-OCRv5_mobile_rec"),
        ("th", "th_PP-OCRv5_mobile_rec"),
    ],
)
def test_get_ocr_model_picks_the_model_for_the_language(code, model):
    assert languages.get_ocr_model(code) == model


def test_old_and_unknown_codes_are_handled():
    assert languages.normalise("zh-CN") == "zh-Hans"
    assert languages.normalise("klingon") == "zh-Hans"
    assert languages.get_ocr_model("zh-CN") == "PP-OCRv6_small_rec"


def test_only_chinese_and_english_have_a_voice():
    assert {language.code for language in languages.LANGUAGES if language.voice} == {"zh-Hans", "zh-Hant", "en"}


def test_other_languages_are_shown_as_plain_words():
    english = dialogue_from_ocr("Paimon", "Welcome to Mondstadt!", Lexicon(), "en")
    assert [token.text for token in english.tokens] == ["Welcome ", "to ", "Mondstadt!"]
    assert english.language == "en" and english.vocabulary == [] and english.grammar == []
    assert all(token.pronunciation is None for token in english.tokens)

    japanese = dialogue_from_ocr("パイモン", "旅人よ", Lexicon(), "ja")
    assert [token.text for token in japanese.tokens] == ["旅", "人", "よ"]  # no spaces: per character


def test_chinese_keeps_the_full_breakdown():
    chinese = dialogue_from_ocr("派蒙", "欢迎来到蒙德", Lexicon(), "zh-Hans")
    assert chinese.language == "zh-Hans" and chinese.segments
