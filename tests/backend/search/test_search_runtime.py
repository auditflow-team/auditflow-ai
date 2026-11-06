"""app.search.runtime: building / reusing the runtime, fail-closed settings, encoder lock, compatibility gate,
and the API's 503 mapping. No DB, no model (test doubles); real-DB reload behaviour is in
test_search_runtime_with_db.py."""

from dataclasses import asdict
import threading
import time
from types import SimpleNamespace
import uuid

from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.api import errors
from app.api import search as search_api
from app.api.deps import get_actor, get_db
from app.api.errors import ApiError
from app.governance.acl import search_allowed_document_ids
from app.governance.audit_trail import ActorContext
from app.search import runtime as rt
from app.search.service import SearchRuntime, SearchService
from rag_service.compat import STEP1_INDEXING_SPEC, STEP1_MODEL_TAG, CorpusConfig, EncoderIncompatible
from rag_service.encoder import EncoderError
from rag_service.fake_encoder import FakeQueryEncoder
from rag_service.hits import AclRetriever
from rag_step1.embedding import EmbeddingSpec
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef

CHUNKER = "structure-v1-800"
CPU_SPEC = EmbeddingSpec(**(asdict(STEP1_INDEXING_SPEC) | {"device": "cpu", "torch_version": "2.11.0+cpu"}))


@pytest.fixture(autouse=True)
def fresh_runtime():
    rt.reset_search_runtime()
    yield
    rt.reset_search_runtime()


def env(tmp_path, **override):
    base = {"SEARCH_CORPUS_MODEL_TAG": STEP1_MODEL_TAG, "SEARCH_CORPUS_CHUNKER_VERSION": CHUNKER,
            "DOCUMENT_STORAGE_PATH": str(tmp_path)}
    return {k: v for k, v in (base | override).items() if v is not None}


class RealishEncoder:
    """Not fake (no is_fake marker): stands in for BgeM3QueryEncoder with a CPU spec."""

    def __init__(self, table=None, delay=0.0):
        self.spec, self.table, self.delay = CPU_SPEC, table or {}, delay
        self.active = self.max_active = 0
        self._count = threading.Lock()

    def _enter(self):
        with self._count:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(self.delay)
        with self._count:
            self.active -= 1

    def encode_texts(self, texts):
        self._enter()
        return np.stack([self.table[t] for t in texts])

    def encode_query(self, text):
        return self.encode_texts([text])[0]


def factory_counter(encoder):
    calls = []

    def make():
        calls.append(1)
        return encoder
    return make, calls


# ---------- settings checked before anything heavy ----------

@pytest.mark.parametrize("missing", ["SEARCH_CORPUS_MODEL_TAG", "SEARCH_CORPUS_CHUNKER_VERSION", "DOCUMENT_STORAGE_PATH"])
def test_missing_setting_fails_closed_without_loading_the_encoder(tmp_path, missing):
    make, calls = factory_counter(RealishEncoder())
    with pytest.raises(rt.RuntimeNotConfigured) as e:
        rt.build_search_runtime(env(tmp_path, **{missing: None}), encoder_factory=make, engine_factory=object)
    assert e.value.reason == "CONFIG_MISSING" and calls == []


def test_unknown_corpus_tag_is_refused_before_loading_the_encoder(tmp_path):
    make, calls = factory_counter(RealishEncoder())
    with pytest.raises(rt.RuntimeNotConfigured) as e:
        rt.build_search_runtime(env(tmp_path, SEARCH_CORPUS_MODEL_TAG=CPU_SPEC.model_tag), encoder_factory=make,
                                engine_factory=object)
    assert e.value.reason == "UNKNOWN_CORPUS" and calls == []


def test_missing_storage_folder_or_database_url_fails_closed(tmp_path):
    make, calls = factory_counter(RealishEncoder())
    with pytest.raises(rt.RuntimeNotConfigured) as e:
        rt.build_search_runtime(env(tmp_path, DOCUMENT_STORAGE_PATH=str(tmp_path / "nope")), encoder_factory=make,
                                engine_factory=object)
    assert e.value.reason == "PAGE_SOURCE_UNAVAILABLE" and calls == []

    def no_db():
        raise RuntimeError("DATABASE_URL 환경변수가 없습니다")
    with pytest.raises(rt.RuntimeNotConfigured) as e:
        rt.build_search_runtime(env(tmp_path), encoder_factory=make, engine_factory=no_db)
    assert e.value.reason == "CONFIG_MISSING" and calls == []


def test_fake_encoder_is_refused_by_the_runtime(tmp_path):
    with pytest.raises(rt.RuntimeNotConfigured) as e:
        rt.build_search_runtime(env(tmp_path), encoder_factory=lambda: FakeQueryEncoder(CPU_SPEC, {}),
                                engine_factory=object)
    assert e.value.reason == "FAKE_ENCODER"


def test_encoder_load_failure_fails_closed(tmp_path):
    def broken():
        raise EncoderError("BGE-M3 could not be loaded: OSError")
    with pytest.raises(rt.RuntimeNotConfigured) as e:
        rt.build_search_runtime(env(tmp_path), encoder_factory=broken, engine_factory=object)
    assert e.value.reason == "ENCODER_ERROR"


def test_successful_build_wires_cache_page_source_and_locked_encoder(tmp_path):
    enc = RealishEncoder()
    parts = rt.build_search_runtime(env(tmp_path), encoder_factory=lambda: enc, engine_factory=object)
    assert parts.config == CorpusConfig(STEP1_MODEL_TAG, CHUNKER)
    assert isinstance(parts.encoder, rt.LockedQueryEncoder) and parts.encoder.spec is CPU_SPEC
    cache = parts.runtime.corpus_cache
    assert (cache.model_tag, cache.chunker_version) == (STEP1_MODEL_TAG, CHUNKER)
    assert callable(parts.runtime.page_source)


# ---------- process-wide reuse ----------

def test_runtime_is_built_once_and_reused_even_under_concurrent_first_calls():
    built = []

    def builder():
        time.sleep(0.05)
        built.append(1)
        return SimpleNamespace(config=SimpleNamespace(model_tag="t", chunker_version="c"), runtime=object())
    got = []
    threads = [threading.Thread(target=lambda: got.append(rt.get_search_runtime(builder))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert built == [1] and len(set(map(id, got))) == 1 and got[0] is not None


def test_a_build_failure_is_remembered_and_not_retried_per_request():
    attempts = []

    def builder():
        attempts.append(1)
        raise rt.RuntimeNotConfigured("ENCODER_ERROR", "model missing")
    assert rt.get_search_runtime(builder) is None and rt.get_search_runtime(builder) is None
    assert attempts == [1] and rt.search_runtime_error().reason == "ENCODER_ERROR"


def test_unexpected_build_error_still_fails_closed():
    def builder():
        raise KeyError("boom")
    assert rt.get_search_runtime(builder) is None and rt.search_runtime_error().reason == "RUNTIME_ERROR"


# ---------- encoder lock ----------

def test_concurrent_query_encoding_is_serialized():
    inner = RealishEncoder({"q": np.eye(1024, dtype=np.float32)[0]}, delay=0.01)
    locked = rt.LockedQueryEncoder(inner)
    threads = [threading.Thread(target=locked.encode_query, args=("q",)) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert inner.max_active == 1


def test_without_the_lock_the_double_would_overlap():  # guards the test above against a vacuous pass
    inner = RealishEncoder({"q": np.eye(1024, dtype=np.float32)[0]}, delay=0.01)
    threads = [threading.Thread(target=inner.encode_query, args=("q",)) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert inner.max_active > 1


# ---------- compatibility gate (CorpusCache build step) ----------

def corpus(n=10, seed=3):
    rng = np.random.default_rng(seed)
    vecs = rng.standard_normal((n, 1024)).astype(np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    docs = [CorpusDocument(DocRef(uuid.uuid4(), "v1.0", "a" * 64), f"DOC-{i:03d}", f"t{i}", None, None, None)
            for i in range(n)]
    chunks = tuple(CorpusChunk(d, 0, 1, 1, None, f"text {i}", f"index {i}") for i, d in enumerate(docs))
    return Corpus("structure", CHUNKER, STEP1_MODEL_TAG, chunks, vecs)


def test_gate_builds_the_existing_retriever_for_a_compatible_corpus():
    c = corpus()
    enc = FakeQueryEncoder(CPU_SPEC, {ch.index_text: v for ch, v in zip(c.chunks, c.vectors)})
    retriever = rt.compatible_retriever_builder(CorpusConfig(STEP1_MODEL_TAG, CHUNKER), enc)(c)
    assert isinstance(retriever, AclRetriever) and retriever.corpus is c


def test_gate_refuses_an_incompatible_corpus():
    c = corpus()
    other = corpus(seed=99).vectors  # unrelated vectors -> cosine far below 0.9999
    enc = FakeQueryEncoder(CPU_SPEC, {ch.index_text: v for ch, v in zip(c.chunks, other)})
    with pytest.raises(EncoderIncompatible) as e:
        rt.compatible_retriever_builder(CorpusConfig(STEP1_MODEL_TAG, CHUNKER), enc)(c)
    assert e.value.reason == "PROBE_FAILED"


# ---------- API: dependency and 503 mapping ----------

SESSION = uuid.uuid4()
HEADERS = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE"}


def header_actor(x_actor_id: str | None = Header(default=None),
                 x_actor_role: str | None = Header(default=None)) -> ActorContext:
    """[TEST ONLY] Stand-in for ``get_actor`` (no DB here, so a people-registry ``get_actor`` cannot run).
    X-Actor-Department is ignored (department None); missing headers keep 403 ACCESS_DENIED."""
    if not x_actor_id or not x_actor_role:
        raise ApiError(403, "ACCESS_DENIED", "요청 주체(X-Actor-Id, X-Actor-Role)가 없습니다")
    return ActorContext(x_actor_id, x_actor_role, None)


def client(service):
    """A private app per call: the overrides live on this app only and never reach ``app.main.app``."""
    app = FastAPI()
    errors.install(app)
    app.include_router(search_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: object()
    app.dependency_overrides[get_actor] = header_actor
    app.dependency_overrides[search_api.get_search_service] = lambda: service
    return TestClient(app)


def service_with(cache):
    item = SimpleNamespace(id=uuid.uuid4(), audit_session_id=SESSION, status="ASSIGNED", product_code=None,
                           lot_code=None, change_number=None)
    svc = SearchService(acl=lambda s, a, i: frozenset({uuid.uuid4()}), runtime=SearchRuntime(cache, lambda ref: []),
                        reader=lambda s, i: item if i == item.id else None, recorder=lambda *a: None)
    body = {"audit_session_id": str(SESSION), "action_item_id": str(item.id), "query_text": "변경 승인"}
    return svc, body


def test_incompatible_corpus_on_reload_is_503_search_not_configured_and_the_cause_is_not_sent():
    class Cache:
        def get(self):
            raise EncoderIncompatible("MODEL_MISMATCH", "revision differs")
    svc, body = service_with(Cache())
    r = client(svc).post("/api/v1/search", json=body, headers=HEADERS)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "SEARCH_UNAVAILABLE" and r.json()["error"]["details"] == {"reason": "SEARCH_NOT_CONFIGURED"}
    assert "MODEL_MISMATCH" not in r.text and "hits" not in r.json()


def test_encoder_failure_at_query_time_is_503_search_failed_not_empty_hits():
    c = corpus()

    class Broken:
        spec = CPU_SPEC

        def encode_query(self, text):
            raise EncoderError("encode failed: RuntimeError")

    class Cache:
        def get(self):
            return AclRetriever(c, Broken().encode_query), None
    svc, body = service_with(Cache())
    svc.acl = lambda s, a, i: frozenset({ch.document.ref.document_id for ch in c.chunks})
    r = client(svc).post("/api/v1/search", json=body, headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"] == {"reason": "SEARCH_FAILED"}


def test_get_search_service_uses_the_real_acl_and_the_process_runtime(monkeypatch):
    runtime = SearchRuntime(object(), lambda ref: [])
    monkeypatch.setattr(search_api, "get_search_runtime", lambda: runtime)
    svc = search_api.get_search_service()
    assert svc.acl is search_allowed_document_ids and svc.runtime is runtime


def test_unconfigured_process_gives_503_search_not_configured(monkeypatch):
    for name in ("SEARCH_CORPUS_MODEL_TAG", "SEARCH_CORPUS_CHUNKER_VERSION"):
        monkeypatch.delenv(name, raising=False)
    svc = search_api.get_search_service()
    assert svc.runtime is None and rt.search_runtime_error().reason == "CONFIG_MISSING"
    body = {"audit_session_id": str(SESSION), "action_item_id": str(uuid.uuid4()), "query_text": "q"}
    r = client(svc).post("/api/v1/search", json=body, headers=HEADERS)
    assert r.status_code == 503 and r.json()["error"]["details"] == {"reason": "SEARCH_NOT_CONFIGURED"}
