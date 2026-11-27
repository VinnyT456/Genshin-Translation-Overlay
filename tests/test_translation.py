"""The offline translation service and its worker, tested with a fake model.

The fake tokenizer and engine stand in for Opus-MT (Marian) and CTranslate2, so these tests
run in a fraction of a second and need no downloaded model. "Translating" a text just puts 译
in front of each word, which makes it easy to see what reached the model. The real model is
exercised by `test_translation_model.py` (marked slow).
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading  # noqa: E402
import time  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from src.capture.languages import LANGUAGES  # noqa: E402
from src.services.translation import service as service_module  # noqa: E402
from src.services.translation.cache import CacheKey, TranslationCache  # noqa: E402
from src.services.translation.config import (  # noqa: E402
    LANGUAGE_CODES,
    TARGET_LANGUAGE,
    TranslationConfig,
    model_problem,
)
from src.services.translation.service import (  # noqa: E402
    ModelUnavailable,
    TranslationService,
    UnsupportedLanguage,
    chinese_punctuation,
)
from src.services.translation.splitting import split_text  # noqa: E402
from src.services.translation.worker import (  # noqa: E402
    ERROR,
    READY,
    UNAVAILABLE,
    TranslationWorker,
)

# ----- fakes -----


class FakeTokenizer:
    """Like a Marian tokenizer: encode() is just the words, no language tag."""

    def __init__(self):
        self.vocab = ["</s>", "▁"]

    def id_of(self, token):
        if token not in self.vocab:
            self.vocab.append(token)
        return self.vocab.index(token)

    def encode(self, text):
        words = [self.id_of(word) for word in text.split()]
        return [*words, self.id_of("</s>")]

    def convert_ids_to_tokens(self, ids):
        return [self.vocab[i] for i in ids]

    def convert_tokens_to_ids(self, tokens):
        return [self.id_of(token) for token in tokens]

    def decode(self, ids, skip_special_tokens=False):
        tokens = [self.vocab[i] for i in ids]
        if skip_special_tokens:
            tokens = [token for token in tokens if token not in ("</s>", "▁")]
        return "".join(tokens)


class FakeEngine:
    """Like a CTranslate2 translator: records every call; answers "<mark>word" per word."""

    def __init__(self, mark="译"):
        self.calls = []
        self.mark = mark
        self.fail = None  # an exception to raise
        self.gate = None  # a threading.Event the call waits for, to hold a translation "in flight"
        self.started = threading.Event()

    def translate_batch(self, sources, beam_size, max_decoding_length, target_prefix=None):
        self.started.set()
        if self.gate is not None:
            self.gate.wait(5)
        if self.fail:
            raise self.fail
        self.calls.append({"sources": sources, "beam": beam_size, "max": max_decoding_length})
        results = []
        for source in sources:
            words = [t for t in source if t not in ("</s>", "▁")]
            hypothesis = [*[self.mark + word for word in words], "</s>"]
            results.append(SimpleNamespace(hypotheses=[hypothesis]))
        return results


def make_service(mark="译", **config):
    engine = FakeEngine(mark)
    service = TranslationService(config=TranslationConfig(**config), engine=engine, tokenizer=FakeTokenizer())
    return service, engine


# ----- language codes -----


def test_every_game_language_has_a_model_code():
    assert {language.code for language in LANGUAGES} == set(LANGUAGE_CODES)


def test_language_mapping_matches_the_spec():
    assert LANGUAGE_CODES["zh-Hans"] == LANGUAGE_CODES["zh-Hant"] == "zh"
    assert "en" in LANGUAGE_CODES and "ja" in LANGUAGE_CODES
    assert TARGET_LANGUAGE == "zh"


def test_unsupported_language_is_rejected():
    service, engine = make_service()
    with pytest.raises(UnsupportedLanguage):
        service.translate("hello", "xx")
    with pytest.raises(ValueError):  # it is a ValueError too
        service.translate_batch(["hello"], "")
    assert engine.calls == []


# ----- inference details -----


def test_marian_sends_plain_tokens_with_default_beam():
    service, engine = make_service()
    service.translate("hello world", "en")
    call = engine.calls[0]
    assert call["sources"] == [["hello", "world", "</s>"]]  # Marian tokens, including EOS
    assert call["beam"] == 1 and call["max"] == 256


def test_pivot_languages_run_two_hops():
    service, engine = make_service()
    assert service.translate("hello", "ja") == "译译hello"  # ja-en then en-zh, each adds 译
    assert len(engine.calls) == 2


def test_beam_size_can_change_without_reloading():
    service, engine = make_service()
    service.beam_size = 4
    service.translate("hello", "en")
    assert engine.calls[0]["beam"] == 4


# ----- empty input -----


def test_empty_input_is_safe_and_never_reaches_the_model():
    service, engine = make_service()
    assert service.translate("", "en") == ""
    assert service.translate("   \n ", "ja") == ""
    assert service.translate_batch(["", " "], "en") == ["", ""]
    assert engine.calls == []


# ----- Chinese in, Chinese out -----


def test_chinese_source_skips_the_model():
    service, engine = make_service()
    assert service.translate("欢迎来到蒙德", "zh-Hans") == "欢迎来到蒙德"
    assert service.translate("歡迎來到蒙德", "zh-Hant", traditional_chinese=True) == "歡迎來到蒙德"
    assert engine.calls == []


def test_chinese_source_is_converted_only_when_the_script_differs():
    service, _ = make_service()
    assert service.translate("欢迎来到蒙德", "zh-Hans", traditional_chinese=True) == "歡迎來到蒙德"
    assert service.translate("歡迎來到蒙德", "zh-Hant") == "欢迎来到蒙德"


def test_output_is_simplified_by_default_and_traditional_on_request():
    service, _ = make_service(mark="國")  # the model wrote a Traditional character
    assert service.translate("hello", "en") == "国hello"
    assert service.translate("hello", "en", traditional_chinese=True) == "國hello"
    simplified, _ = make_service(mark="国")
    assert simplified.translate("hello", "en", traditional_chinese=True) == "國hello"


def test_punctuation_next_to_chinese_becomes_chinese_punctuation():
    assert chinese_punctuation("欢迎来到Mondstadt,旅行者!") == "欢迎来到Mondstadt，旅行者！"
    assert chinese_punctuation("你好.") == "你好。"
    assert chinese_punctuation("价格是3.5元") == "价格是3.5元"  # numbers are left alone
    assert chinese_punctuation("Hello, world!") == "Hello, world!"  # no Chinese: untouched


# ----- the cache -----


def test_repeated_text_comes_from_the_cache():
    service, engine = make_service()
    first = service.translate_detailed("hello", "en")
    second = service.translate_detailed("hello", "en")
    assert (first.cached, second.cached) == (False, True)
    assert first.text == second.text
    assert len(engine.calls) == 1 and service.model_runs == 1


def test_cache_tells_languages_and_scripts_apart():
    service, engine = make_service()
    service.translate("hello", "en")
    service.translate("hello", "de")  # direct de-zh, one hop like en
    service.translate("hello", "en", traditional_chinese=True)  # same text, another script
    assert len(engine.calls) == 3
    service.translate("hello", "de")
    assert len(engine.calls) == 3


def test_cache_is_bounded_and_forgets_the_least_recently_used():
    cache = TranslationCache(max_size=2)
    keys = [CacheKey("en", "zh", text, False) for text in ("a", "b", "c")]
    cache.put(keys[0], "A")
    cache.put(keys[1], "B")
    assert cache.get(keys[0]) == "A"  # touching "a" makes "b" the oldest
    cache.put(keys[2], "C")
    assert cache.get(keys[1]) is None and cache.get(keys[0]) == "A" and len(cache) == 2


def test_failed_translations_are_not_cached():
    service, engine = make_service()
    engine.fail = RuntimeError("out of memory")
    assert service.translate_detailed("hello", "en").error == "out of memory"
    engine.fail = None
    result = service.translate_detailed("hello", "en")
    assert result.ok and not result.cached and result.text == "译hello"


# ----- batches -----


def test_batch_keeps_order_and_runs_the_model_once():
    service, engine = make_service()
    assert service.translate_batch(["one", "", "two three"], "en") == ["译one", "", "译two译three"]
    assert len(engine.calls) == 1 and len(engine.calls[0]["sources"]) == 2


def test_identical_texts_in_a_batch_are_translated_once():
    service, engine = make_service()
    assert service.translate_batch(["same", "same", "other"], "en") == ["译same", "译same", "译other"]
    assert [source[0] for source in engine.calls[0]["sources"]] == ["same", "other"]


def test_batch_only_sends_uncached_texts_to_the_model():
    service, engine = make_service()
    service.translate("cached", "en")
    results = service.translate_batch_detailed(["cached", "fresh"], "en")
    assert [r.cached for r in results] == [True, False]
    assert [source[0] for source in engine.calls[1]["sources"]] == ["fresh"]


# ----- failure -----


def test_failure_keeps_the_original_text_and_reports_it():
    service, engine = make_service()
    engine.fail = RuntimeError("boom")
    result = service.translate_detailed("hello there", "en")
    assert result.text == "hello there" and result.error == "boom" and not result.ok
    assert service.translate("hello there", "en") == "hello there"  # the plain call keeps it too


# ----- long text -----


def test_long_text_is_split_into_sentences_and_nothing_is_lost():
    service, engine = make_service(max_input_tokens=8)
    text = "one two three. four five six. seven eight nine. ten eleven twelve."
    result = service.translate(text, "en")
    assert len(engine.calls[0]["sources"]) > 1  # several pieces, run as one batch
    for word in text.replace(".", "").split():
        assert f"译{word}" in result  # every word was translated


def count_words(text):
    return len(text.split())


def test_split_keeps_short_text_whole():
    assert split_text("hello world", count_words, 10) == ["hello world"]
    assert split_text("   ", count_words, 10) == []


def test_split_cuts_at_sentences_then_clauses_then_words():
    pieces = split_text("a b c. d e f. g h i.", count_words, 4)
    assert pieces == ["a b c.", "d e f.", "g h i."]
    assert split_text("one two three four five six seven eight", count_words, 3) == [
        "one two three",
        "four five six",
        "seven eight",
    ]
    clauses = split_text("a b c, d e f, g h i", count_words, 4)
    assert clauses == ["a b c,", "d e f,", "g h i"]


def test_split_cuts_text_without_spaces():
    pieces = split_text("あ" * 10, len, 4)
    assert "".join(pieces) == "あ" * 10 and all(len(piece) <= 4 for piece in pieces)


# ----- loading -----


def test_a_broken_default_pair_folder_is_reported(tmp_path):
    broken = tmp_path / "en-zh"
    broken.mkdir()
    (broken / "model.bin").write_bytes(b"x")
    problem = model_problem(tmp_path)
    assert problem and "incomplete" in problem


def test_switching_source_language_reuses_already_loaded_pairs(monkeypatch):
    service, engine = make_service()
    real_load = TranslationService.load_pair

    def guarded(self, pair):
        # Pairs start preloaded in test mode; load_pair must not try to download.
        return real_load(self, pair)

    monkeypatch.setattr(TranslationService, "load_pair", guarded)
    for language in ("en", "ja", "ko", "ru", "en", "th"):
        service.translate(f"text {language}", language)
    # en once; ja/ko/ru/th each pivot (2 hops); second en is cache hit.
    assert len(engine.calls) == 1 + 2 + 2 + 2 + 2


def test_the_tokenizer_is_never_used_by_two_requests_at_once():
    service, engine = make_service()
    inside = []

    original = engine.translate_batch

    def slow(*args, **kwargs):
        inside.append(service.lock.locked())  # the service must hold its lock around the model
        time.sleep(0.02)
        return original(*args, **kwargs)

    engine.translate_batch = slow
    threads = [threading.Thread(target=service.translate, args=(f"t{i}", "ja")) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert inside and all(inside)


# ----- the worker -----


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_for(app, condition, timeout=3.0):
    """Run the Qt event loop until `condition()` is true (signals from the thread arrive here)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    app.processEvents()
    return condition()


class Harness:
    """A worker built on a fake model, with its signals collected."""

    def __init__(self, app, engine=None, factory=None):
        self.app = app
        self.engine = engine or FakeEngine()
        self.constructions = 0

        def default_factory(config, _settings):
            self.constructions += 1
            return TranslationService(config=config, engine=self.engine, tokenizer=FakeTokenizer())

        self.worker = TranslationWorker(TranslationConfig(), service_factory=factory or default_factory)
        self.results = []
        self.states = []
        self.worker.result.connect(self.results.append)
        self.worker.status.connect(lambda state, detail: self.states.append((state, detail)))

    def start(self):
        self.worker.start()
        assert wait_for(self.app, lambda: self.worker.state != "initializing")

    def stop(self):
        self.worker.stop()


@pytest.fixture
def harness(app):
    created = []

    def make(**kwargs):
        h = Harness(app, **kwargs)
        created.append(h)
        return h

    yield make
    for h in created:
        h.stop()


def test_worker_loads_the_model_once_and_translates(harness, app):
    h = harness()
    h.start()
    assert h.states[0][0] == "initializing" and h.worker.state == READY
    request = h.worker.submit(["hello", "Paimon"], "en")
    assert wait_for(app, lambda: h.results)
    result = h.results[0]
    assert (result.request_id, result.texts, result.cached, result.error) == (request, ("译hello", "译Paimon"), False, None)
    assert h.constructions == 1


def test_worker_reports_cached_results(harness, app):
    h = harness()
    h.start()
    h.worker.submit(["hello"], "en")
    assert wait_for(app, lambda: len(h.results) == 1)
    h.worker.submit(["hello"], "en")
    assert wait_for(app, lambda: len(h.results) == 2)
    assert [r.cached for r in h.results] == [False, True]
    assert len(h.engine.calls) == 1


def test_switching_language_keeps_the_same_model(harness, app):
    h = harness()
    h.start()
    h.worker.submit(["hello"], "en")
    assert wait_for(app, lambda: len(h.results) == 1)
    h.worker.invalidate()
    h.worker.submit(["konnichiwa"], "ja")
    assert wait_for(app, lambda: len(h.results) == 2)
    assert h.constructions == 1
    # Japanese pivots through English: first hop is ja-en on the same fake engine.
    assert h.engine.calls[1]["sources"][0][0] == "konnichiwa"


def test_an_old_request_is_replaced_by_a_newer_one(harness, app):
    engine = FakeEngine()
    engine.gate = threading.Event()
    h = harness(engine=engine)
    h.start()
    first = h.worker.submit(["first"], "en")
    assert engine.started.wait(2)  # the first is now inside the model
    waiting = h.worker.submit(["waiting"], "en")  # queued behind it...
    newest = h.worker.submit(["newest"], "en")  # ...and replaced by this
    engine.gate.set()
    assert wait_for(app, lambda: h.results)
    app.processEvents()
    assert [r.request_id for r in h.results] == [newest]  # the stale ones never arrive
    assert first != newest and waiting != newest
    assert h.results[0].texts == ("译newest",)


def test_invalidate_drops_a_translation_in_flight(harness, app):
    engine = FakeEngine()
    engine.gate = threading.Event()
    h = harness(engine=engine)
    h.start()
    h.worker.submit(["hello"], "en")
    assert engine.started.wait(2)
    h.worker.invalidate()  # e.g. the source language changed
    engine.gate.set()
    time.sleep(0.1)
    app.processEvents()
    assert h.results == []


def test_asking_for_the_same_thing_twice_does_nothing_new(harness, app):
    engine = FakeEngine()
    engine.gate = threading.Event()
    h = harness(engine=engine)
    h.start()
    first = h.worker.submit(["hello"], "en")
    assert engine.started.wait(2)
    assert h.worker.submit(["hello"], "en") == first  # same text, same language: no new request
    assert h.worker.submit(["hello"], "fr") != first  # another language is different work
    engine.gate.set()
    assert wait_for(app, lambda: h.results)


def test_asking_again_after_the_answer_arrived_gets_a_new_answer(harness, app):
    # E.g. translation switched off and on again for the line on screen: the HUD waits for a
    # result, so a request that was already answered must not be treated as "still pending".
    h = harness()
    h.start()
    first = h.worker.submit(["hello"], "en")
    assert wait_for(app, lambda: len(h.results) == 1)
    second = h.worker.submit(["hello"], "en")
    assert second != first
    assert wait_for(app, lambda: len(h.results) == 2)
    assert [r.request_id for r in h.results] == [first, second] and h.results[1].cached


def test_a_missing_model_is_reported_and_nothing_crashes(harness, app):
    def factory(config, settings=None):
        raise ModelUnavailable("not prepared. Prepare it once with: ...")

    h = harness(factory=factory)
    h.start()
    assert h.worker.state == UNAVAILABLE and "not prepared" in h.worker.detail
    h.worker.submit(["hello"], "en")  # still accepted, quietly ignored
    time.sleep(0.05)
    app.processEvents()
    assert h.results == []


def test_an_unexpected_startup_error_is_reported(harness, app):
    def factory(config, settings=None):
        raise MemoryError()

    h = harness(factory=factory)
    h.start()
    assert h.worker.state == ERROR


def test_an_inference_error_becomes_a_result_and_the_worker_keeps_going(harness, app):
    h = harness()
    h.start()
    h.engine.fail = RuntimeError("model crashed")
    h.worker.submit(["hello"], "en")
    assert wait_for(app, lambda: len(h.results) == 1)
    assert h.results[0].error == "model crashed" and h.results[0].texts == ("hello",)  # original kept
    h.engine.fail = None
    h.worker.submit(["again"], "en")
    assert wait_for(app, lambda: len(h.results) == 2)
    assert h.results[1].error is None


def test_an_unsupported_language_is_an_error_result_not_a_crash(harness, app):
    h = harness()
    h.start()
    h.worker.submit(["hello"], "xx")
    assert wait_for(app, lambda: h.results)
    assert "Unsupported language" in h.results[0].error


def test_stopping_during_a_translation_is_graceful(harness, app):
    engine = FakeEngine()
    engine.gate = threading.Event()
    h = harness(engine=engine)
    h.start()
    h.worker.submit(["hello"], "en")
    assert engine.started.wait(2)
    engine.gate.set()
    h.worker.stop()  # must return, and must not emit afterwards
    app.processEvents()
    assert h.worker.thread is not None and not h.worker.thread.is_alive()


def test_module_does_not_load_the_model_on_import():
    assert not hasattr(service_module, "ctranslate2")  # imported only inside TranslationService.load
