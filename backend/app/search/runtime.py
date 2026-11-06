"""Search runtime wiring (담당: 최윤지) — Search Runtime Wiring STEP 1.

    CorpusConfig.from_env -> CPU BgeM3QueryEncoder (in this backend process, behind a lock)
      -> CorpusCache(build = check_compatibility + AclRetriever) -> SearchRuntime(corpus_cache, page_source)

- Retrieval is the existing code unchanged (``rag_service.hits.search_hits``: hybrid_doc, N=50, RRF k=60).
- Settings (no new variable names beyond PR #75): ``SEARCH_CORPUS_MODEL_TAG``, ``SEARCH_CORPUS_CHUNKER_VERSION``,
  ``DOCUMENT_STORAGE_PATH`` (PDF files, #77), ``DATABASE_URL``. The model cache is the standard Hugging Face cache
  (``HF_HUB_CACHE`` / ``HF_HOME``); offline use is ``HF_HUB_OFFLINE=1``.
- Settings are checked **before** the encoder is built, so nothing loads torch when search is not configured.
- The encoder runs in this process for now (ADR-011 draft, fallback option A). It stays behind the
  ``QueryEncoder`` interface so the planned AI container client can replace it.
- Fake encoders (``is_fake``) are refused. Encoding is serialized by a lock (requests run in a thread pool).
- The compatibility check runs inside ``CorpusCache``'s build step, i.e. on the first load **and on every reload**
  (re-index, hash change). If it fails, the request fails closed; the previous corpus is never served instead.
- The runtime is built once per process (lock). A failure is remembered as well (the model is not reloaded on every
  request); fixing the settings needs a restart. ``reset_search_runtime()`` is for tests.
- Page texts come from ``rag_service.pages.StoredPdfPageSource`` (**temporary**, in memory, from the stored PDFs)
  until the ``document_pages`` DB adapter exists.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import logging
import os
import threading

from sqlalchemy import select

from app import search as _ai_path  # noqa: F401  (puts ai/ on the import path)
from app.db.models import Document
from app.governance.file_access import FILES_DIR_ENV
from app.search.service import SearchRuntime

from rag_service.compat import CorpusConfig, EncoderIncompatible, check_compatibility
from rag_service.corpus import CorpusCache
from rag_service.encoder import EncoderError, QueryEncoder
from rag_service.hits import AclRetriever
from rag_service.pages import StoredPdfPageSource

logger = logging.getLogger(__name__)


class RuntimeNotConfigured(RuntimeError):
    """Search runtime could not be built. ``reason`` is a server-side cause (logged, not sent to clients)."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class LockedQueryEncoder:
    """Serializes calls into the wrapped encoder (one model instance shared by request threads)."""

    def __init__(self, encoder: QueryEncoder):
        if getattr(encoder, "is_fake", False):
            raise RuntimeNotConfigured("FAKE_ENCODER", "A fake (test-only) encoder cannot serve searches")
        self._encoder = encoder
        self._lock = threading.Lock()
        self.spec = encoder.spec

    def encode_texts(self, texts):
        with self._lock:
            return self._encoder.encode_texts(texts)

    def encode_query(self, text: str):
        with self._lock:
            return self._encoder.encode_query(text)


def compatible_retriever_builder(config: CorpusConfig, encoder: QueryEncoder) -> Callable:
    """``CorpusCache`` build step: check the (re)loaded corpus against the encoder, then build the retriever."""

    def build(corpus):
        report = check_compatibility(config, encoder, corpus)  # raises EncoderIncompatible
        logger.info("search corpus %s/%s compatible with %s: min cosine %.7f over %d probe chunks, ignored %s",
                    report.model_tag, report.chunker_version, report.running_model_tag, report.min_cosine,
                    len(report.probe_chunks), sorted(report.ignored_differences))
        return AclRetriever(corpus, encoder.encode_query)

    return build


def document_locator(engine) -> Callable:
    """document_id -> (file_name, version) from ``documents``, on its own read-only connection."""

    def locate(document_id):
        with engine.connect() as conn:
            row = conn.execute(select(Document.file_name, Document.version).where(Document.id == document_id)).first()
            conn.rollback()
        return None if row is None else (row[0], row[1])

    return locate


def _default_encoder() -> QueryEncoder:
    from rag_service.encoder import BgeM3QueryEncoder  # torch is imported only here
    return BgeM3QueryEncoder()


def _default_engine():
    from app.db.session import get_engine
    return get_engine()


@dataclass(frozen=True)
class RuntimeParts:
    """What ``build_search_runtime`` assembled (kept for logs and tests)."""

    config: CorpusConfig
    encoder: LockedQueryEncoder
    runtime: SearchRuntime


def build_search_runtime(environ: Mapping[str, str] | None = None, *,
                         encoder_factory: Callable[[], QueryEncoder] = _default_encoder,
                         engine_factory: Callable = _default_engine) -> RuntimeParts:
    env = os.environ if environ is None else environ
    try:
        config = CorpusConfig.from_env(env)
    except EncoderIncompatible as exc:
        raise RuntimeNotConfigured(exc.reason, str(exc)) from exc
    files_dir = (env.get(FILES_DIR_ENV) or "").strip()
    if not files_dir:
        raise RuntimeNotConfigured("CONFIG_MISSING", f"{FILES_DIR_ENV} is not set (needed for page texts)")
    try:
        engine = engine_factory()
    except RuntimeError as exc:  # e.g. DATABASE_URL missing (app.db.session)
        raise RuntimeNotConfigured("CONFIG_MISSING", str(exc)) from exc
    try:
        page_source = StoredPdfPageSource(files_dir, document_locator(engine))
    except Exception as exc:
        raise RuntimeNotConfigured("PAGE_SOURCE_UNAVAILABLE", str(exc)) from exc
    try:
        encoder = LockedQueryEncoder(encoder_factory())
    except RuntimeNotConfigured:
        raise
    except (EncoderError, ValueError) as exc:
        raise RuntimeNotConfigured("ENCODER_ERROR", str(exc)) from exc
    cache = CorpusCache(engine, config.model_tag, config.chunker_version,
                        build=compatible_retriever_builder(config, encoder))
    return RuntimeParts(config, encoder, SearchRuntime(cache, page_source))


_lock = threading.Lock()
_state: dict = {}  # {"parts": RuntimeParts} or {"error": RuntimeNotConfigured}


def get_search_runtime(builder: Callable[[], RuntimeParts] = build_search_runtime) -> SearchRuntime | None:
    """The process-wide runtime, or ``None`` if it cannot be built (the API then answers 503, never empty hits)."""
    with _lock:
        if not _state:
            try:
                _state["parts"] = builder()
                logger.info("search runtime ready: corpus %s / %s", _state["parts"].config.model_tag,
                            _state["parts"].config.chunker_version)
            except RuntimeNotConfigured as exc:
                _state["error"] = exc
                logger.warning("search runtime not configured (%s): %s", exc.reason, exc)
            except Exception as exc:  # unexpected: still fail closed, but keep the cause in the log
                _state["error"] = RuntimeNotConfigured("RUNTIME_ERROR", f"{type(exc).__name__}: {exc}")
                logger.exception("search runtime could not be built")
        parts = _state.get("parts")
        return parts.runtime if parts else None


def search_runtime_error() -> RuntimeNotConfigured | None:
    return _state.get("error")


def reset_search_runtime() -> None:
    """Tests only: forget the built runtime / remembered failure."""
    with _lock:
        _state.clear()
