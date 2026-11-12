"""근거 추출(rag_service.evidence)과 근거 답변 검증(rag_service.answer)의 오프라인 테스트.

가짜 코퍼스·가짜 페이지 원문·httpx.MockTransport(OpenAI)만 사용합니다. 실제 네트워크·API 키·DB 없음.
X14(근거 없음 probe)는 ai/rag_routing/labels/no_evidence_probes_v0.json에서 읽고 평가셋에는 넣지 않습니다.
"""

from dataclasses import replace
import json
import logging
from pathlib import Path
from types import SimpleNamespace
import uuid

import httpx
import numpy as np
import pytest

from rag_service import answer as AN
from rag_service.evidence import extract_evidence
from rag_service.external_policy import ExternalTransferPolicy
from rag_service.hits import AclRetriever, HitInconsistency, search_hits
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_step2.scope import UNRESTRICTED, Scope

ALLOW, DENY = ExternalTransferPolicy("synthetic_only"), ExternalTransferPolicy("deny")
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


# ---------------------------------------------------------------- generator (mock OpenAI)

def completion(content, finish="stop", refusal=None, model="gpt-4o-mini-2024-07-18"):
    return {"id": "c", "object": "chat.completion", "created": 0, "model": model, "system_fingerprint": "fp",
            "choices": [{"index": 0, "finish_reason": finish, "logprobs": None,
                         "message": {"role": "assistant", "content": content, "refusal": refusal}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}}


def generator(handler, policy=ALLOW, key=KEY, calls=None):
    def h(request):
        if calls is not None:
            calls.append(json.loads(request.content))
        return handler(request)
    return AN.AnswerGenerator(key, policy, http_client=httpx.Client(transport=httpx.MockTransport(h)))


def test_generator_request_and_cost(ev):
    calls = []
    raw = {"answer_status": "ANSWERED", "claims": [{"statement": "기준은 라벨 대조 기록 완전성입니다.",
                                                    "evidence_id": eid(ev, CAPA), "quote": "라벨 대조 기록 완전성"}]}
    a = generator(lambda r: httpx.Response(200, json=completion(json.dumps(raw, ensure_ascii=False))), calls=calls) \
        .generate(QUERY, ev)
    assert a.status == "ANSWERED" and a.cost_usd == round(1000 * 0.15 / 1e6 + 100 * 0.60 / 1e6, 8)
    (body,) = calls
    assert body["model"] == "gpt-4o-mini-2024-07-18" and body["temperature"] == 0
    assert body["response_format"]["json_schema"]["strict"] is True
    enum = body["response_format"]["json_schema"]["schema"]["properties"]["claims"]["items"]["properties"]["evidence_id"]["enum"]
    assert enum == [e.evidence_id for e in ev]
    assert body["messages"][0]["content"] == AN.SYSTEM_PROMPT and CAPA in body["messages"][1]["content"]


@pytest.mark.parametrize("handler, status, reason", [
    (lambda r: httpx.Response(500, json={"error": {"message": "x"}}), "UNAVAILABLE", "LLM_ERROR:InternalServerError"),
    (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), "UNAVAILABLE", "LLM_ERROR:APITimeoutError"),
    (lambda r: httpx.Response(200, json=completion(None, refusal="no")), "NO_EVIDENCE", "MODEL_REFUSAL"),
    (lambda r: httpx.Response(200, json=completion('{"answer_status": "ANS', finish="length")), "NO_EVIDENCE",
     "INCOMPLETE:length"),
    (lambda r: httpx.Response(200, json=completion("not json")), "NO_EVIDENCE", "INVALID_OUTPUT"),
])
def test_generator_failures(ev, handler, status, reason):
    calls = []
    a = generator(handler, calls=calls).generate(QUERY, ev)
    assert (a.status, a.reason) == (status, reason) and len(calls) == 1  # no retry


@pytest.mark.parametrize("policy, key, evidence, reason", [
    (DENY, KEY, "ev", "TRANSFER_NOT_ALLOWED"), (ALLOW, None, "ev", "NOT_CONFIGURED"),
    (ALLOW, KEY, [], "NO_CANDIDATE_EVIDENCE"),
])
def test_no_external_call_when_not_allowed_or_nothing_to_ground(ev, policy, key, evidence, reason):
    calls = []
    a = generator(lambda r: httpx.Response(200, json=completion("{}")), policy=policy, key=key, calls=calls) \
        .generate(QUERY, ev if evidence == "ev" else evidence)
    assert a.reason == reason and calls == []


def test_x14_no_evidence_probe(ev):
    """X14: 문서에 평가 등급이 없는 질문. 판정 규칙 문장(함정)만 있을 때 답을 만들지 않아야 함."""
    (x14,) = json.loads(PROBES.read_text(encoding="utf-8"))["items"]
    assert x14["query_id"] == "X14" and x14["expected_behavior"].startswith("NO_EVIDENCE")
    trap = [e for e in ev if RULE in e.text]
    assert trap  # the rule sentence is present as candidate evidence
    no = generator(lambda r: httpx.Response(200, json=completion('{"answer_status": "NO_EVIDENCE", "claims": []}')))
    assert no.generate(x14["query"], trap).status == "NO_EVIDENCE"
    invented = {"answer_status": "ANSWERED", "claims": [{"statement": "SUP-02 평가 등급은 A입니다.",
                                                         "evidence_id": trap[0].evidence_id, "quote": "평가 등급 A"}]}
    bad = generator(lambda r: httpx.Response(200, json=completion(json.dumps(invented, ensure_ascii=False))))
    a = bad.generate(x14["query"], trap)
    assert (a.status, a.reason) == ("NO_EVIDENCE", "QUOTE_NOT_IN_SOURCE") and a.citations == ()


def test_logs_have_no_key_question_or_source_text(ev, caplog):
    caplog.set_level(logging.DEBUG)
    raw = {"answer_status": "ANSWERED", "claims": [{"statement": "기준은 라벨 대조 기록 완전성입니다.",
                                                    "evidence_id": eid(ev, CAPA), "quote": "라벨 대조 기록 완전성"}]}
    generator(lambda r: httpx.Response(200, json=completion(json.dumps(raw, ensure_ascii=False)))).generate("비밀질문", ev)
    assert KEY not in caplog.text and "비밀질문" not in caplog.text and "라벨 대조" not in caplog.text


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
