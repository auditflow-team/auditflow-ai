"""Document Focus (문서별 소제목 1개 + 근거 요약) — 가짜 코퍼스·페이지·백엔드만 사용. 실제 네트워크·모델 호출 없음.

PROPOSED, 백업 브랜치 ``backup/gpt-document-focus``. 같은 프롬프트·스키마·검증을 Ollama·OpenAI 백엔드가 공유하는지,
외부 백엔드가 승인 스위치 없이 호출되지 않는지, 검증 규칙이 숫자·식별자 의미를 바꾸지 않는지 확인합니다.
"""

import json
from types import SimpleNamespace
import uuid

import pytest

from rag_service import document_focus as F
from rag_service.answer import ANSWERED, NO_EVIDENCE, UNAVAILABLE, Completion
from rag_service.openai_backend import DEFAULT_MODEL, OpenAIDocumentBackend, openai_backend_from_env
from rag_step2.corpus import CorpusChunk, CorpusDocument, DocRef


def ref(n, version="v1.0"):
    return DocRef(uuid.UUID(int=n), version, f"{n:064x}")


def doc(n, title, version="v1.0"):
    return CorpusDocument(ref(n, version), f"DOC-{n:03d}", title, None, None, None)


D1, D2 = doc(1, "원자재 변경 Validation Report"), doc(2, "Stability 보고서")
T1 = ["DOC-001 | VR-0412 | v1.0 제목 블록", "1. 목적\n이 보고서는 CHG-2507 변경의 Validation 결과를 정리한다.",
      "4. 세부 결과\n함량 시험 결과 98.7%로 기준 95.0~105.0%를 충족하였다. 승인일은 2025-07-18이다.",
      "4. 세부 결과\n추가 표: Lot L-2507 재시험 없음."]
CHUNKS = (
    CorpusChunk(D1, 0, 1, 1, None, T1[0], T1[0]),
    CorpusChunk(D1, 1, 1, 1, "1. 목적", T1[1], T1[1]),
    CorpusChunk(D1, 2, 2, 2, "4. 세부 결과", T1[2], T1[2]),
    CorpusChunk(D1, 3, 2, 2, "4. 세부 결과", T1[3], T1[3]),
    CorpusChunk(D2, 0, 1, 1, "1. 시험 조건", "1. 시험 조건\n25℃/60%RH 장기 보관 12개월.", "x"),
)
PAGES = {ref(1): [SimpleNamespace(page=1, text=T1[0] + "\n" + T1[1]), SimpleNamespace(page=2, text=T1[2] + "\n" + T1[3])],
         ref(2): [SimpleNamespace(page=1, text="1. 시험 조건\n25℃/60%RH 장기 보관 12개월.")]}
QUESTION = "CHG-2507 Validation 함량 시험 결과는 얼마였나요?"


def hit(d, rank):
    return SimpleNamespace(document=d.ref, title=d.title, snippet="", page=1, relevance_score=1.0 / rank, rank=rank)


HITS = [hit(D1, 1), hit(D2, 2)]
ALLOWED = {ref(1).document_id, ref(2).document_id}


class FakeBackend:
    """[TEST ONLY] 문서 제목별로 정해 둔 JSON을 돌려주고, 받은 user 메시지를 기록."""

    def __init__(self, replies, *, runs_locally=True, model="fake-model", error=None, finish="stop"):
        self.replies, self.runs_locally, self.model, self.error, self.finish = replies, runs_locally, model, error, finish
        self.calls = []

    def complete(self, system, user, schema):
        self.calls.append({"system": system, "user": user, "schema": schema})
        if self.error:
            raise self.error
        title = next(t for t in self.replies if f"문서: {t}" in user)
        return Completion(json.dumps(self.replies[title], ensure_ascii=False), self.finish, None, self.model, 1200, 80)


GOOD = {"status": "FOUND", "section_id": "S3", "evidence_quote": "함량 시험 결과 98.7%로 기준 95.0~105.0%를 충족하였다.",
        "summary": "함량 시험 결과는 98.7%로 기록되어 있으며 기준은 95.0~105.0%입니다."}
NONE = {"status": "NOT_FOUND", "section_id": "NONE", "evidence_quote": "", "summary": ""}


def service(backend, **kw):
    return F.DocumentFocusService(backend, **kw)


# --- 섹션 복원 ---------------------------------------------------------------


def test_sections_are_rebuilt_in_order_and_merge_consecutive_chunks_of_one_section():
    secs = F.build_sections(CHUNKS, ref(1))
    assert [(s.section_id, s.label, s.page_start, s.page_end) for s in secs] == [
        ("S1", F.HEADER_LABEL, 1, 1), ("S2", "1. 목적", 1, 1), ("S3", "4. 세부 결과", 2, 2)]
    assert "98.7%" in secs[2].text and "L-2507" in secs[2].text  # 두 청크가 한 소제목으로 합쳐짐


def test_only_the_exact_docref_is_used_stale_version_has_no_sections():
    assert F.build_sections(CHUNKS, ref(1, version="v2.0")) == []


# --- 서비스: 문서별 독립 호출 ---------------------------------------------------


def test_each_top5_document_gets_one_independent_call_and_order_is_kept():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE})
    out = service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert [f.document for f in out] == [h.document for h in HITS]  # Top5 순서·DocRef 그대로
    assert len(be.calls) == 2  # 문서당 1회
    assert "98.7%" in be.calls[0]["user"] and "25℃" not in be.calls[0]["user"]  # 다른 문서 본문이 섞이지 않음
    assert "25℃" in be.calls[1]["user"] and "98.7%" not in be.calls[1]["user"]
    a, b = out
    assert (a.status, a.section_path, a.page, a.reason) == (ANSWERED, "4. 세부 결과", 2, None)
    assert a.evidence_quote == GOOD["evidence_quote"] and a.summary == GOOD["summary"]
    assert (b.status, b.reason, b.summary, b.section_path) == (NO_EVIDENCE, "MODEL_NOT_FOUND", None, None)


def test_parallel_run_returns_the_same_result_in_hit_order():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE})
    seq = service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    par = service(FakeBackend({D1.title: GOOD, D2.title: NONE}), max_parallel=5).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert [(f.document, f.status, f.section_path) for f in seq] == [(f.document, f.status, f.section_path) for f in par]


def test_schema_offers_only_this_documents_section_ids():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE})
    service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    enum = be.calls[0]["schema"]["json_schema"]["schema"]["properties"]["section_id"]["enum"]
    assert enum == ["S1", "S2", "S3", "NONE"]
    assert be.calls[0]["schema"]["json_schema"]["strict"] is True


# --- 외부 전송 차단 (contracts §0-3) --------------------------------------------


def test_external_backend_is_never_called_without_the_approval_switch():
    be = FakeBackend({D1.title: GOOD, D2.title: GOOD}, runs_locally=False)
    out = service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert be.calls == []  # 네트워크 호출 전 차단
    assert {(f.status, f.reason) for f in out} == {(UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED")}
    assert all(f.summary is None for f in out)


def test_external_backend_runs_only_with_explicit_approval():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE}, runs_locally=False)
    out = service(be, external_transfer_approved=True).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert len(be.calls) == 2 and out[0].status == ANSWERED


@pytest.mark.parametrize("env, expected", [({}, False), ({F.EXTERNAL_DOC_TRANSFER_ENV: "yes"}, False),
                                           ({F.EXTERNAL_DOC_TRANSFER_ENV: " approved "}, True)])
def test_approval_switch_is_exact(env, expected):
    assert F.external_transfer_approved(env) is expected


def test_documents_outside_acl_or_with_another_version_are_not_sent():
    be = FakeBackend({D1.title: GOOD, D2.title: GOOD})
    stale = SimpleNamespace(document=ref(1, version="v2.0"), title=D1.title, snippet="", page=1, relevance_score=1.0, rank=1)
    out = service(be).run(CHUNKS, PAGES.get, QUESTION, [stale, hit(D2, 2)], {ref(1).document_id})  # D2 ACL 밖
    assert [(f.status, f.reason) for f in out] == [(UNAVAILABLE, "DOCUMENT_VERSION_MISMATCH"), (UNAVAILABLE, "OUTSIDE_ACL")]
    assert be.calls == []


def test_model_error_and_incomplete_output_never_show_a_summary():
    out = service(FakeBackend({}, error=TimeoutError("slow"))).run(CHUNKS, PAGES.get, QUESTION, HITS[:1], ALLOWED)
    assert (out[0].status, out[0].reason, out[0].summary) == (UNAVAILABLE, "MODEL_ERROR", None)
    out = service(FakeBackend({D1.title: GOOD}, finish="length")).run(CHUNKS, PAGES.get, QUESTION, HITS[:1], ALLOWED)
    assert (out[0].status, out[0].reason, out[0].summary) == (F.UNVERIFIED, "INCOMPLETE_OUTPUT", None)


# --- 검증 규칙 -----------------------------------------------------------------


def _check(**changes):
    raw = {**GOOD, **changes}
    return F.validate_focus(raw, F.build_sections(CHUNKS, ref(1)), PAGES[ref(1)])


def test_whitespace_differences_in_the_quote_are_allowed():
    status, reason, *_ = _check(evidence_quote="함량  시험\n결과 98.7%로 기준 95.0~105.0%를 충족하였다.")
    assert (status, reason) == (ANSWERED, None)


@pytest.mark.parametrize("changes, reason", [
    ({"evidence_quote": "함량 시험 결과 98.1%로 기준 95.0~105.0%를 충족하였다."}, "QUOTE_NOT_IN_SECTION"),  # 숫자 바뀜
    ({"section_id": "S2"}, "QUOTE_NOT_IN_SECTION"),  # 인용이 고른 소제목에 없음
    ({"evidence_quote": "25℃/60%RH 장기 보관 12개월."}, "QUOTE_NOT_IN_SECTION"),  # 다른 문서 원문
    ({"section_id": "S9"}, "UNKNOWN_SECTION"),
    ({"summary": "함량 시험 결과는 99.7%입니다."}, "UNSUPPORTED_FACT"),  # 요약 숫자가 원문과 다름
    ({"summary": "함량 결과는 Lot L-2508 기준을 충족했습니다."}, "UNSUPPORTED_FACT"),  # 원문에 없는 Lot
    ({"summary": "함량 98.7%로 기준을 충족하므로 제출해도 됩니다."}, "JUDGMENT_EXPRESSION"),
    ({"summary": "x" * (F.MAX_SUMMARY + 1)}, "INVALID_SUMMARY"),
    ({"evidence_quote": "결과"}, "INVALID_QUOTE"),
    ({"summary": "보관 조건과 장비 교정 이력 정리입니다."}, "LOW_OVERLAP"),
])
def test_invalid_outputs_are_unverified_and_never_shown(changes, reason):
    status, why, *_ , summary, quote = _check(**changes)
    assert (status, why, summary, quote) == (F.UNVERIFIED, reason, None, None)


def test_page_is_taken_from_where_the_quote_actually_is_inside_the_section():
    status, reason, section, page, summary, quote = _check()
    assert (status, section.label, page) == (ANSWERED, "4. 세부 결과", 2)


# --- 백엔드 선택·OpenAI 어댑터 ----------------------------------------------------


class FakeOpenAIClient:
    def __init__(self, content, finish="stop"):
        self.kw, self.content, self.finish = None, content, finish
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.kw = kw
        msg = SimpleNamespace(content=self.content, refusal=None)
        return SimpleNamespace(model="gpt-5.4-mini-2026-03-17", choices=[SimpleNamespace(message=msg, finish_reason=self.finish)],
                               usage=SimpleNamespace(prompt_tokens=2500, completion_tokens=120))


def test_openai_adapter_uses_the_same_schema_temperature_zero_and_an_output_cap():
    client = FakeOpenAIClient(json.dumps(GOOD, ensure_ascii=False))
    be = OpenAIDocumentBackend("unused", client=client, max_output_tokens=300)
    out = service(be, external_transfer_approved=True).run(CHUNKS, PAGES.get, QUESTION, HITS[:1], ALLOWED)
    assert out[0].status == ANSWERED and (out[0].input_tokens, out[0].output_tokens) == (2500, 120)
    assert client.kw["model"] == DEFAULT_MODEL == "gpt-5.4-mini" and client.kw["temperature"] == 0
    assert client.kw["max_completion_tokens"] == 300
    assert client.kw["response_format"]["json_schema"]["name"] == "document_focus"
    assert be.runs_locally is False


def test_backend_selection_from_env_is_fail_closed():
    assert F.focus_service_from_env({}) is None
    assert F.focus_service_from_env({F.BACKEND_ENV: "openai"}) is None  # 키 없음
    assert F.focus_service_from_env({F.BACKEND_ENV: "ollama"}) is None  # 로컬 URL 없음
    assert F.focus_service_from_env({F.BACKEND_ENV: "gemini"}) is None
    assert openai_backend_from_env({}) is None


def test_openai_selected_without_approval_is_built_but_blocked():
    svc = F.focus_service_from_env({F.BACKEND_ENV: "openai", "OPENAI_API_KEY": "sk-test-not-real"})
    if svc is None:
        pytest.skip("openai package not installed in this environment")
    assert svc.backend_name == "openai" and svc.transfer_allowed() is False and svc.max_parallel == 5


def test_ollama_selection_builds_a_local_backend_without_network():
    svc = F.focus_service_from_env({F.BACKEND_ENV: "ollama", "EVIDENCE_ANSWER_LOCAL_URL": "http://127.0.0.1:11434"})
    assert svc is not None and svc.backend_name == "ollama" and svc.transfer_allowed() is True and svc.max_parallel == 1
