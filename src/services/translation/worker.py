"""The background thread that translates dialogue, so the HUD and capture never wait for it.

The HUD talks to `TranslationWorker` and nothing else:

    worker.submit(["Hello"], "en", False, "zh-Hans") -> returns a request number straight away
    worker.result                           <- Qt signal: a `TranslationResult` for a request
    worker.status                           <- Qt signal: initializing / ready / unavailable / error
    worker.invalidate()                     -> forget everything pending (language changed...)

Rules that keep the screen honest:
    * Only the newest request matters. The queue holds one request; a newer one replaces a
      waiting one, and a result for a request that is no longer the newest is thrown away.
    * Every request has a number (`request_id`). The HUD only shows a result whose number is
      the one it is waiting for, so an old translation can never appear under new dialogue.
    * `invalidate()` makes every earlier request stale, including one that is already running.
    * Asking again for exactly what is still waiting or running does nothing new. Once it
      has been answered, asking again is a new request (it is answered from the cache).

Marian pairs load on this thread when a request needs them. A missing pair reports an error for
that route without preventing another prepared route from working.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import QObject, pyqtSignal

from src.latest_queue import LatestQueue
from src.log import log
from src.models.settings import AppSettings
from src.services.translation.config import TranslationConfig
from src.services.translation.factory import build_translation_service, engine_settings_key
from src.services.translation.service import ModelUnavailable

# What `TranslationWorker.status` reports.
INITIALIZING = "initializing"  # loading the model
READY = "ready"
UNAVAILABLE = "unavailable"  # no usable model; the detail says how to prepare one
ERROR = "error"  # something unexpected went wrong while loading

_RELOAD = object()  # queued on the worker thread to rebuild the engine


@dataclass(frozen=True)
class TranslationRequest:
    """One piece of work: a few texts (the line and the speaker's name) to translate."""

    request_id: int
    texts: tuple[str, ...]
    source_language: str
    traditional_chinese: bool
    target_language: str = "zh-Hans"

    def same_work_as(self, other: TranslationRequest) -> bool:
        return (self.texts, self.source_language, self.traditional_chinese, self.target_language) == (
            other.texts,
            other.source_language,
            other.traditional_chinese,
            other.target_language,
        )


@dataclass(frozen=True)
class TranslationResult:
    """The answer to a `TranslationRequest`."""

    request_id: int
    texts: tuple[str, ...]  # one per requested text, in order; the original where it failed
    cached: bool  # every text that needed translating came from the cache
    error: str | None  # why something failed; None when all went well


class TranslationWorker(QObject):
    """Owns the translation engine and a thread that runs it."""

    result = pyqtSignal(object)  # TranslationResult
    status = pyqtSignal(str, str)  # (state, detail)

    def __init__(
        self,
        config: TranslationConfig | None = None,
        parent=None,
        settings: AppSettings | None = None,
        service_factory: Callable | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or TranslationConfig()
        self.settings = settings or AppSettings()
        self.service_factory = service_factory or (
            lambda cfg, app_settings: build_translation_service(app_settings, cfg)
        )
        self.service = None
        self.beam_size = self.config.beam_size
        self._engine_key = engine_settings_key(self.settings)
        self._reload_pending = False

        self.state = INITIALIZING  # the latest status, for whoever connects late
        self.detail = ""
        self.requests: LatestQueue = LatestQueue()  # holds only the newest request
        self.lock = threading.Lock()  # guards `generation` and `latest`
        self.generation = 0  # the id of the newest request; anything older is stale
        self.latest: TranslationRequest | None = None  # the newest request still wanted
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    # ----- lifecycle (main thread) -----

    def start(self) -> None:
        """Start loading the model in the background. Does nothing if already started."""
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, name="translation", daemon=True)
            self.thread.start()

    def stop(self) -> None:
        """Stop the thread. A translation already running finishes, but its result is dropped."""
        self.stopping.set()
        self.requests.replace(None)  # wakes the thread so it can leave
        if self.thread is not None:
            self.thread.join(timeout=2)

    @property
    def started(self) -> bool:
        return self.thread is not None

    def set_beam_size(self, beam_size: int) -> None:
        """Change how carefully the model searches (1 = fastest, 4 = most careful)."""
        self.beam_size = beam_size

    def configure(self, settings: AppSettings) -> None:
        """Apply settings; reload the engine when the backend or llama paths change."""
        self.settings = settings
        self.config = TranslationConfig.from_settings(settings)
        self.beam_size = settings.translation_beam_size
        key = engine_settings_key(settings)
        if key != self._engine_key:
            self._engine_key = key
            self._reload_pending = True
            self.service = None
            self.set_state(INITIALIZING)
            if self.thread is not None:
                self.requests.replace(_RELOAD)

    # ----- requests (main thread) -----

    def submit(
        self,
        texts: list[str],
        source_language: str,
        traditional_chinese: bool = False,
        target_language: str = "zh-Hans",
    ) -> int:
        """Ask for `texts` to be translated. Returns the request number the result will carry."""
        with self.lock:
            candidate = TranslationRequest(
                self.generation + 1, tuple(texts), source_language, traditional_chinese, target_language
            )
            if self.latest is not None and self.latest.same_work_as(candidate):
                return self.latest.request_id  # already asked: no second request
            self.generation = candidate.request_id
            self.latest = candidate
        self.requests.replace(candidate)
        return candidate.request_id

    def invalidate(self) -> None:
        """Make every request so far stale: nothing pending or running will be shown."""
        with self.lock:
            self.generation += 1
            self.latest = None
        self.requests.drop()

    def is_current(self, request_id: int) -> bool:
        """True while `request_id` is the newest request and was not invalidated."""
        with self.lock:
            return request_id == self.generation and self.latest is not None

    # ----- the thread -----

    def run(self) -> None:
        """The thread's whole life: load the model once, then answer requests until stopped."""
        self.load_service()
        while not self.stopping.is_set():
            request = self.requests.get()  # blocks until a request (or the stop signal) arrives
            if request is None:  # `stop()` puts None in the slot to wake us
                break
            if request is _RELOAD or self._reload_pending or self.service is None:
                self.load_service()
                self._reload_pending = False
                if request is _RELOAD:
                    continue
            if not isinstance(request, TranslationRequest):
                continue
            if not self.is_current(request.request_id):
                continue  # a newer request came in while this one waited
            if self.service is None:
                # The engine failed to load (status already says why). Without this the
                # `assert` in `process` killed the thread and translation never ran again.
                self.fail(request, self.detail or "translation engine is not loaded")
                continue
            try:
                self.process(request)
            except Exception as error:  # never let one request end the thread
                message = str(error) or type(error).__name__
                log("translation", f"unexpected error: {message}")
                self.report_failure(request, message)

    def fail(self, request: TranslationRequest, message: str) -> None:
        """Tell the HUD why this request could not run, then allow the same text to retry."""
        log("translation", f"request {request.request_id} ignored: {message}")
        self.report_failure(request, message)

    def report_failure(self, request: TranslationRequest, message: str) -> None:
        """Finish a current request with an error instead of leaving the HUD in 'Translating'."""
        with self.lock:
            if (
                self.stopping.is_set()
                or request.request_id != self.generation
                or self.latest is None
                or self.latest.request_id != request.request_id
            ):
                return
            self.latest = None
        self.emit(
            "result",
            TranslationResult(request.request_id, request.texts, False, message),
        )

    def load_service(self) -> None:
        """Load the translation service and glossary; bilingual pairs load when requested."""
        self.set_state(INITIALIZING)
        try:
            self.service = self.service_factory(self.config, self.settings)
            if not getattr(self.service, "_test_mode", False):
                glossary = getattr(self.service, "glossary", None)
                if glossary is not None:
                    log(
                        "terms",
                        f"glossary ready ({glossary.entry_count} surfaces"
                        f"{'; from ' + ', '.join(glossary.loaded_from) if glossary.loaded_from else ''})",
                    )
                if self.settings.translation_backend != "marian":
                    self.service.warmup()
        except ModelUnavailable as error:
            log("translation", f"unavailable: {error}")
            self.set_state(UNAVAILABLE, str(error))
        except Exception as error:  # anything else must not take the app down either
            log("translation", f"could not start: {error}")
            self.set_state(ERROR, str(error) or type(error).__name__)
        else:
            log("translation", "service ready.")
            self.set_state(READY)

    def process(self, request: TranslationRequest) -> None:
        """Translate one request and send the result, unless it went stale meanwhile."""
        assert self.service is not None
        self.service.beam_size = self.beam_size
        try:
            outcomes = self.service.translate_batch_detailed(
                list(request.texts),
                request.source_language,
                request.traditional_chinese,
                request.target_language,
            )
            texts = tuple(outcome.text for outcome in outcomes)
            errors = [outcome.error for outcome in outcomes if outcome.error]
            # "Cached" means every text that really needed translating was already known. Empty
            # texts (a line with no speaker name) were never translated, so they must not count.
            translated = [outcome for outcome in outcomes if outcome.text]
            cached = bool(translated) and all(outcome.cached for outcome in translated)
            answer = TranslationResult(request.request_id, texts, cached, errors[0] if errors else None)
        except Exception as error:  # an unsupported language, or a bug: report, keep running
            log("translation", f"error: {error}")
            answer = TranslationResult(request.request_id, request.texts, False, str(error) or type(error).__name__)

        # A newer request, an invalidation or a shutdown while the model was busy: drop it.
        # Answered: it no longer counts as "already asked", so the same text can be asked for
        # again (e.g. translation switched off and on for the line on screen) and gets a reply.
        # This is cleared in the same locked step as the staleness check and BEFORE emitting:
        # otherwise a duplicate `submit` in between is deduplicated against a request whose
        # result was already sent (and possibly ignored by the HUD), and no reply ever comes.
        with self.lock:
            if self.stopping.is_set() or request.request_id != self.generation or self.latest is None:
                return
            self.latest = None
        self.emit("result", answer)

    def set_state(self, state: str, detail: str = "") -> None:
        self.state, self.detail = state, detail
        self.emit("status", state, detail)

    def emit(self, signal_name: str, *args) -> None:
        try:
            getattr(self, signal_name).emit(*args)
        except RuntimeError:  # Qt already deleted this object: the app is shutting down
            self.stopping.set()
