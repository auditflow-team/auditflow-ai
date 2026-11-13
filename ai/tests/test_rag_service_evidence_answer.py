"""근거 추출(rag_service.evidence)과 근거 답변 검증(rag_service.answer)의 오프라인 테스트.

가짜 코퍼스·가짜 페이지 원문·로컬 백엔드 Fake만 사용합니다. 실제 네트워크·API 키·DB 없음.
X14(근거 없음 probe)는 ai/rag_routing/labels/no_evidence_probes_v0.json에서 읽고 평가셋에는 넣지 않습니다.
"""

from dataclasses import replace
import json
import logging
from pathlib import Path
from types import SimpleNamespace
import uuid

import numpy as np
import pytest

from rag_service import answer as AN
from rag_service.evidence import extract_evidence
from rag_service.external_policy import ExternalTransferPolicy
from rag_service.hits import AclRetriever, HitInconsistency, search_hits
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_step2.scope import UNRESTRICTED, Scope

KEY = "sk-test-not-real"
PROBES = Path(__file__).resolve().parents[1] / "rag_routing" / "labels" / "no_evidence_probes_v0.json"


def doc(key, change="CHG-2507"):
    return CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, key), "v1.0", key[-1] * 64), key, f"제목 {key}",
                          "P-01", None, change)


A, B, C, D = doc("DOC-00a"), doc("DOC-00b"), doc("DOC-00c"), doc("DOC-00d", change="CHG-2508")
CAPA = "효과성은 후속 3개 RM-17 입고 Lot에 대한 라벨 대조 기록 완전성 및 불일치 발생 시 격리·QA 통보 적시성을 기준으로 확인한다."
RULE = "판정 규칙 위험 등급은 품질 영향과 자료 충분성을 함께 고려한다."
PAGES = {
    A.ref: [SimpleNamespace(page=1, text="1. 목적\n\nCAPA 효과성 기록\n"), SimpleNamespace(page=2, text=f"2. 기준\n\n{CAPA}\n")],
    B.ref: [SimpleNamespace(page=1, text=f"3. 판정\n\n{RULE}\n")],
    C.ref: [SimpleNamespace(page=1, text="CAPA 효과성 비공개 원문 3개 Lot\n")],
    D.ref: [SimpleNamespace(page=1, text="CHG-2508 CAPA 효과성 기준\n")],
}
CHUNKS = (
    CorpusChunk(A, 0, 1, 1, "1. 목적", PAGES[A.ref][0].text, "CAPA 효과성 기록"),
    CorpusChunk(A, 1, 2, 2, "2. 기준", PAGES[A.ref][1].text, "효과성 기준 3개 Lot 라벨 대조"),
    CorpusChunk(B, 0, 1, 1, "3. 판정", PAGES[B.ref][0].text, "판정 규칙 위험 등급"),
    CorpusChunk(C, 0, 1, 1, None, PAGES[C.ref][0].text, "CAPA 효과성 비공개 원문"),
    CorpusChunk(D, 0, 1, 1, None, PAGES[D.ref][0].text, "CHG-2508 CAPA 효과성 기준"),
)
CORPUS = Corpus("operational", "structure-v1-800", "tag", CHUNKS, np.eye(5, dtype=np.float32))
RETRIEVER = AclRetriever(CORPUS, lambda q: np.ones(5, dtype=np.float32) / np.sqrt(5))
SCOPE = Scope(change_number="CHG-2507")
ALL = {d.ref.document_id for d in (A, B, C, D)}
QUERY = "CAPA 효과성 기준 3개 Lot 알려줘"


def top5(allowed=ALL, scope=SCOPE):
    return search_hits(RETRIEVER, QUERY, scope, allowed, 5, PAGES.get)


# ---------------------------------------------------------------- evidence

def test_evidence_only_from_top5_acl_and_scope():
    hits = top5(allowed={A.ref.document_id, B.ref.document_id, D.ref.document_id})  # C denied by ACL
    hit_docs = {h.document for h in hits}
    assert C.ref not in hit_docs and D.ref not in hit_docs  # ACL and scope (CHG-2508) applied by B0
    ev = extract_evidence(RETRIEVER, QUERY, SCOPE, {A.ref.document_id, B.ref.document_id, D.ref.document_id},
                          hits, PAGES.get)
    assert ev and {e.document for e in ev} <= hit_docs
    assert all(e.document != C.ref and e.document != D.ref for e in ev)
    capa = next(e for e in ev if CAPA in e.text)
    assert (capa.page_start, capa.section_path, capa.first_page) == (2, "2. 기준", 2)
    assert capa.page_of("후속 3개 RM-17 입고 Lot") == 2 and capa.page_of("없는 구절") is None
    assert [e.evidence_id for e in ev] == [f"E{i}" for i in range(1, len(ev) + 1)]


def test_evidence_never_widens_beyond_top5_even_if_acl_allows_more():
    hits = [h for h in top5() if h.document == A.ref]  # pretend B0 returned only A
    ev = extract_evidence(RETRIEVER, QUERY, SCOPE, ALL, hits, PAGES.get)
    assert ev and {e.document for e in ev} == {A.ref}


def test_acl_removed_after_search_means_no_evidence_from_that_document():
    hits = top5()
    ev = extract_evidence(RETRIEVER, QUERY, SCOPE, {B.ref.document_id}, hits, PAGES.get)  # A not allowed any more
    assert all(e.document == B.ref for e in ev)
    assert extract_evidence(RETRIEVER, QUERY, SCOPE, set(), hits, PAGES.get) == []


def test_docref_mismatch_is_skipped_and_changed_page_text_is_an_error():
    hits = top5()
    stale = [replace(h, document=DocRef(h.document.document_id, "v0.9", h.document.sha256)) for h in hits]
    assert extract_evidence(RETRIEVER, QUERY, SCOPE, ALL, stale, PAGES.get) == []
    changed = dict(PAGES)
    changed[A.ref] = [PAGES[A.ref][0], SimpleNamespace(page=2, text="바뀐 원문\n")]
    with pytest.raises(HitInconsistency):
        extract_evidence(RETRIEVER, QUERY, SCOPE, ALL, hits, changed.get)


def test_per_document_and_total_caps():
    ev = extract_evidence(RETRIEVER, QUERY, UNRESTRICTED, ALL, top5(scope=UNRESTRICTED), PAGES.get,
                          max_evidence=2, max_per_document=1)
    assert len(ev) == 2 and len({e.document for e in ev}) == 2


# ---------------------------------------------------------------- validation (pure)

@pytest.fixture(scope="module")
def ev():
    return extract_evidence(RETRIEVER, QUERY, SCOPE, ALL, top5(), PAGES.get)


def eid(ev, text):
    return next(e.evidence_id for e in ev if text in e.text)


def test_valid_answer_is_accepted_with_page_citation(ev):
    a = AN.validate({"answer_status": "ANSWERED", "claims": [
        {"statement": "효과성은 후속 3개 RM-17 입고 Lot의 라벨 대조 기록 완전성으로 확인합니다.",
         "evidence_id": eid(ev, CAPA), "quote": "후속 3개 RM-17 입고 Lot에 대한 라벨 대조 기록 완전성"}]}, ev)
    assert a.status == "ANSWERED" and a.reason is None
    (c,) = a.citations
    assert c.page == 2 and c.document == A.ref and c.section_path == "2. 기준" and c.quote in CAPA
    assert a.claims[0].citation_id == c.citation_id and "3개" in a.text


@pytest.mark.parametrize("claim, reason", [
    ({"statement": "평가 등급은 A로 기록되어 있습니다.", "evidence_id": "E1", "quote": "평가 등급 A"}, "QUOTE_NOT_IN_SOURCE"),
    ({"statement": "후속 5개 Lot을 확인합니다.", "evidence_id": None, "quote": "후속 3개 RM-17 입고 Lot"}, "UNSUPPORTED_FACT"),
    ({"statement": "RM-18 Lot을 확인합니다.", "evidence_id": None, "quote": "후속 3개 RM-17 입고 Lot"}, "UNSUPPORTED_FACT"),
    ({"statement": "이 기준을 충족했으니 감사에 제출해도 됩니다.", "evidence_id": None, "quote": "후속 3개 RM-17 입고 Lot"},
     "JUDGMENT_EXPRESSION"),
    ({"statement": "적격합니다.", "evidence_id": None, "quote": "후속 3개 RM-17 입고 Lot"}, "JUDGMENT_EXPRESSION"),
    ({"statement": "효과성 기준이 있습니다.", "evidence_id": "E99", "quote": "후속 3개"}, "UNKNOWN_EVIDENCE_ID"),
    ({"statement": "효과성 기준이 있습니다.", "evidence_id": None, "quote": "후속"}, "QUOTE_TOO_SHORT"),
    ({"statement": "", "evidence_id": None, "quote": "후속 3개 RM-17 입고 Lot"}, "INVALID_STATEMENT"),
])
def test_hallucinated_or_judgmental_claims_withhold_the_whole_answer(ev, claim, reason):
    claim = dict(claim, evidence_id=claim["evidence_id"] or eid(ev, CAPA))
    good = {"statement": "효과성 기준은 라벨 대조 기록 완전성입니다.", "evidence_id": eid(ev, CAPA),
            "quote": "라벨 대조 기록 완전성"}
    a = AN.validate({"answer_status": "ANSWERED", "claims": [good, claim]}, ev)
    assert (a.status, a.reason) == ("NO_EVIDENCE", reason) and a.claims == () and a.text is None


def test_quote_from_another_evidence_block_is_rejected(ev):
    a = AN.validate({"answer_status": "ANSWERED", "claims": [
        {"statement": "위험 등급은 품질 영향을 고려합니다.", "evidence_id": eid(ev, CAPA), "quote": "위험 등급은 품질 영향"}]}, ev)
    assert (a.status, a.reason) == ("NO_EVIDENCE", "QUOTE_NOT_IN_SOURCE")


@pytest.mark.parametrize("raw, reason", [
    ({"answer_status": "NO_EVIDENCE", "claims": []}, "MODEL_NO_EVIDENCE"),
    ({"answer_status": "ANSWERED", "claims": []}, "EMPTY_ANSWER"),
    ({"answer_status": "MAYBE", "claims": []}, "INVALID_OUTPUT"),
    ({"claims": []}, "INVALID_OUTPUT"),
    ({"answer_status": "ANSWERED", "claims": [{"statement": "x", "evidence_id": "E1", "quote": "라벨 대조 기록"}] * 7},
     "TOO_MANY_CLAIMS"),
])
def test_status_shapes(ev, raw, reason):
    assert (AN.validate(raw, ev).status, AN.validate(raw, ev).reason) == ("NO_EVIDENCE", reason)


# ---------------------------------------------------------------- generator (local backend fake)
# 외부(OpenAI) 답변 생성기는 제거됐습니다 (문서 발췌 외부 전송 금지, contracts §0-3 PROPOSED). 생성기 테스트는
# 로컬 백엔드 인터페이스(LocalAnswerBackend)를 구현한 Fake로 같은 검증(요청 형식·실패 처리·재시도 없음·로그)을 합니다.

class FakeLocalBackend:
    """[TEST ONLY] 로컬 모델 백엔드 대역 (Qwen3-8B 자리). 네트워크 없음. 받은 요청을 calls에 남깁니다."""

    def __init__(self, reply=None, *, model="qwen3:8b", runs_locally=True, calls=None):
        self.reply, self.model, self.runs_locally = reply, model, runs_locally
        self.calls = calls if calls is not None else []

    def complete(self, system, user, schema):
        self.calls.append({"system": system, "user": user, "schema": schema})
        out = self.reply(system, user, schema) if callable(self.reply) else self.reply
        if isinstance(out, Exception):
            raise out
        return out


def done(content, finish="stop", refusal=None, model="qwen3:8b"):
    return AN.Completion(content, finish, refusal, model, 1000, 100)


def generator(reply, calls=None, **kw):
    return AN.LocalAnswerGenerator(FakeLocalBackend(reply, calls=calls, **kw))


def test_generator_request(ev):
    calls = []
    raw = {"answer_status": "ANSWERED", "claims": [{"statement": "기준은 라벨 대조 기록 완전성입니다.",
                                                    "evidence_id": eid(ev, CAPA), "quote": "라벨 대조 기록 완전성"}]}
    a = generator(done(json.dumps(raw, ensure_ascii=False)), calls=calls).generate(QUERY, ev)
    assert a.status == "ANSWERED" and a.model == "qwen3:8b" and (a.input_tokens, a.output_tokens) == (1000, 100)
    (body,) = calls
    assert body["schema"]["json_schema"]["strict"] is True
    enum = body["schema"]["json_schema"]["schema"]["properties"]["claims"]["items"]["properties"]["evidence_id"]["enum"]
    assert enum == [e.evidence_id for e in ev]
    assert body["system"] == AN.SYSTEM_PROMPT and CAPA in body["user"]


@pytest.mark.parametrize("reply, status, reason", [
    (RuntimeError("local server 500"), "UNAVAILABLE", "LOCAL_MODEL_ERROR"),
    (TimeoutError("slow"), "UNAVAILABLE", "LOCAL_MODEL_ERROR"),
    (done(None, refusal="no"), "NO_EVIDENCE", "MODEL_REFUSAL"),
    (done('{"answer_status": "ANS', finish="length"), "NO_EVIDENCE", "INCOMPLETE_OUTPUT"),
    (done("not json"), "NO_EVIDENCE", "INVALID_OUTPUT"),
])
def test_generator_failures(ev, reply, status, reason):
    calls = []
    a = generator(reply, calls=calls).generate(QUERY, ev)
    assert (a.status, a.reason) == (status, reason) and len(calls) == 1  # no retry, normalized code only


@pytest.mark.parametrize("backend_kw", [{"runs_locally": False}, {"runs_locally": None}, {"runs_locally": "yes"}])
def test_external_or_unmarked_backend_is_rejected_before_any_call(ev, backend_kw):
    calls = []
    with pytest.raises(AN.ExternalAnswerBackendRejected):
        AN.LocalAnswerGenerator(FakeLocalBackend(done("{}"), calls=calls, **backend_kw))
    assert calls == []


def test_backend_switched_to_external_after_construction_is_blocked(ev):
    calls = []
    backend = FakeLocalBackend(done("{}"), calls=calls)
    gen = AN.LocalAnswerGenerator(backend)
    backend.runs_locally = False
    a = gen.generate(QUERY, ev)
    assert (a.status, a.reason) == ("UNAVAILABLE", "EXTERNAL_ANSWER_BLOCKED") and calls == []


def test_nothing_to_ground_makes_no_call(ev):
    calls = []
    a = generator(done("{}"), calls=calls).generate(QUERY, [])
    assert (a.status, a.reason) == ("NO_EVIDENCE", "NO_CANDIDATE_EVIDENCE") and calls == []


@pytest.mark.parametrize("env", [
    {}, {"EXTERNAL_LLM_TRANSFER": "synthetic_only", "OPENAI_API_KEY": KEY, "EVIDENCE_ANSWER_OPENAI_API_KEY": KEY,
         "EVIDENCE_ANSWER_MODEL": "gpt-4o-mini-2024-07-18", "EVIDENCE_ANSWER_ENABLED": "true"},
])
def test_synthetic_only_and_external_keys_never_build_an_answer_generator(env):
    """synthetic_only·외부 키를 넣어도 문서 발췌를 외부로 보낼 생성기는 만들어지지 않음 (로컬 미설정 → None)."""
    assert AN.answer_generator_from_env(env) is None


def test_there_is_no_external_answer_path_or_document_transfer_switch():
    src = Path(AN.__file__).read_text(encoding="utf-8")
    assert "import openai" not in src and "OpenAI(" not in src and not hasattr(AN, "AnswerGenerator")
    for mode in ("deny", "synthetic_only"):
        assert not hasattr(ExternalTransferPolicy(mode), "document_allowed")  # EXTERNAL_LLM_TRANSFER = router only


def test_x14_no_evidence_probe(ev):
    """X14: 문서에 평가 등급이 없는 질문. 판정 규칙 문장(함정)만 있을 때 답을 만들지 않아야 함."""
    (x14,) = json.loads(PROBES.read_text(encoding="utf-8"))["items"]
    assert x14["query_id"] == "X14" and x14["expected_behavior"].startswith("NO_EVIDENCE")
    trap = [e for e in ev if RULE in e.text]
    assert trap  # the rule sentence is present as candidate evidence
    no = generator(done('{"answer_status": "NO_EVIDENCE", "claims": []}'))
    assert no.generate(x14["query"], trap).status == "NO_EVIDENCE"
    invented = {"answer_status": "ANSWERED", "claims": [{"statement": "SUP-02 평가 등급은 A입니다.",
                                                         "evidence_id": trap[0].evidence_id, "quote": "평가 등급 A"}]}
    bad = generator(done(json.dumps(invented, ensure_ascii=False)))
    a = bad.generate(x14["query"], trap)
    assert (a.status, a.reason) == ("NO_EVIDENCE", "QUOTE_NOT_IN_SOURCE") and a.citations == ()


@pytest.mark.parametrize("reply", ["ok", RuntimeError("secret-detail 라벨 대조")])
def test_logs_have_no_question_source_text_or_error_detail(ev, caplog, reply):
    caplog.set_level(logging.DEBUG)
    raw = {"answer_status": "ANSWERED", "claims": [{"statement": "기준은 라벨 대조 기록 완전성입니다.",
                                                    "evidence_id": eid(ev, CAPA), "quote": "라벨 대조 기록 완전성"}]}
    out = done(json.dumps(raw, ensure_ascii=False)) if reply == "ok" else reply
    generator(out).generate("비밀질문", ev)
    assert "비밀질문" not in caplog.text and "라벨 대조" not in caplog.text and "secret-detail" not in caplog.text


# ---------------------------------------------------------------- numberless / contradictory claims (heuristics)

def _single(quote):
    from rag_service.evidence import Evidence
    return [Evidence("E1", A.ref, "t", 1, 1, None, quote, ((1, quote),), 1)]


@pytest.mark.parametrize("quote, statement, cited, expected", [
    ("격리 상태를 유지하고 QA에 통보한다.", "격리 상태를 유지하고 QA에 통보합니다.", "격리 상태를 유지하고 QA에 통보한다",
     ("ANSWERED", None)),
    ("CoA 적합만으로 사용 승인을 결론 내리지 않는다.", "CoA 적합이면 사용 승인으로 결론 내립니다.",
     "CoA 적합만으로 사용 승인을 결론 내리지 않는다", ("NO_EVIDENCE", "POLARITY_MISMATCH")),
    ("시료를 격리 구역으로 옮겼다.", "시료를 격리 구역으로 옮기지 않았습니다.", "시료를 격리 구역으로 옮겼다",
     ("NO_EVIDENCE", "POLARITY_MISMATCH")),
    ("격리 상태를 유지하고 QA에 통보한다.", "공급업체 평가는 A등급으로 완료되었습니다.", "격리 상태를 유지하고",
     ("NO_EVIDENCE", "LOW_OVERLAP")),
])
def test_numberless_claims_polarity_and_overlap(quote, statement, cited, expected):
    a = AN.validate({"answer_status": "ANSWERED", "claims": [{"statement": statement, "evidence_id": "E1",
                                                              "quote": cited}]}, _single(quote))
    assert (a.status, a.reason) == expected


def test_overlap_measure():
    assert AN.content_overlap("변경 승인일은 2025-07-18이다.", "변경 승인일 2025-07-18") >= AN.MIN_OVERLAP
    assert AN.content_overlap("전혀 다른 문장", "격리 상태") == 0.0 and AN.content_overlap("", "x") == 0.0
