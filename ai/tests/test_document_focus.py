"""Document Focus v2 (본문 근거 우선 탐색 → 소제목 역매핑 → 근거 요약) — 가짜 코퍼스·페이지·백엔드만. 실제 네트워크·모델 호출 없음.

PROPOSED, 백업 브랜치 ``backup/gpt-document-focus``. 확인: 모델에는 본문 전체가 줄 번호와 함께 가고 소제목 목록·소제목 칸이 없음,
소제목 출처는 서버가 근거 줄의 실제 위치로 정함, 요약은 근거 줄에만 대조, 외부 백엔드는 승인 스위치 없이 호출되지 않음.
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
# 줄 번호 (문서 순서): L1 머리말 | L2 '1. 목적'(제목) L3 | L4 '4. 세부 결과'(제목) L5 L6(줄바꿈으로 끊긴 날짜) L7 | L8(제목 반복) L9
T1 = ["DOC-001 | VR-0412 | v1.0 제목 블록", "1. 목적\n이 보고서는 CHG-2507 변경의 Validation 결과를 정리한다.",
      "4. 세부 결과\n함량 시험 결과 98.7%로 기준 95.0~105.0%를 충족하였다.\n승인일은 2025-07-\n18이다.",
      "4. 세부 결과\n추가 표: Lot L-2507 재시험 없음."]
CHUNKS = (
    CorpusChunk(D1, 0, 1, 1, None, T1[0], T1[0]),
    CorpusChunk(D1, 1, 1, 1, "1. 목적", T1[1], T1[1]),
    CorpusChunk(D1, 2, 2, 2, "4. 세부 결과", T1[2], T1[2]),
    CorpusChunk(D1, 3, 2, 2, "4. 세부 결과", T1[3], T1[3]),
    CorpusChunk(D2, 0, 1, 1, "1. 시험 조건", "1. 시험 조건\n25℃/60%RH 장기 보관 12개월.", "x"),
)
# 파서 페이지 원문은 청크와 줄바꿈 위치가 다를 수 있음 (공백 차이는 무시하고 글자·순서로 대조)
PAGES = {ref(1): [SimpleNamespace(page=1, text=T1[0] + "\n" + T1[1]),
                  SimpleNamespace(page=2, text="4. 세부 결과 함량 시험 결과 98.7%로 기준\n95.0~105.0%를 충족하였다. 승인일은 2025-07-18이다.\n"
                                               "4. 세부 결과\n추가 표: Lot L-2507 재시험 없음.")],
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


GOOD = {"status": "FOUND", "evidence_lines": [5], "answer_scope": "FULL", "summary": "함량 시험 결과는 98.7%로 기준 95.0~105.0%를 충족했습니다."}
NONE = {"status": "NOT_FOUND", "evidence_lines": [], "answer_scope": "PARTIAL", "summary": ""}


def service(backend, **kw):
    return F.DocumentFocusService(backend, **kw)


def lines():
    return F.build_lines(F.build_sections(CHUNKS, ref(1)))


# --- 본문 복원·줄 번호 ----------------------------------------------------------


def test_sections_are_rebuilt_in_order_and_merge_consecutive_chunks_of_one_section():
    secs = F.build_sections(CHUNKS, ref(1))
    assert [(s.label, s.page_start, s.page_end) for s in secs] == [(F.HEADER_LABEL, 1, 1), ("1. 목적", 1, 1), ("4. 세부 결과", 2, 2)]
    assert F.build_sections(CHUNKS, ref(1, version="v2.0")) == []  # 정확히 같은 DocRef만


def test_every_body_line_is_numbered_in_document_order_and_knows_its_real_section():
    ls = lines()
    assert [(ln.line_no, ln.section.label, ln.heading) for ln in ls] == [
        (1, F.HEADER_LABEL, False), (2, "1. 목적", True), (3, "1. 목적", False), (4, "4. 세부 결과", True),
        (5, "4. 세부 결과", False), (6, "4. 세부 결과", False), (7, "4. 세부 결과", False), (8, "4. 세부 결과", True),
        (9, "4. 세부 결과", False)]
    assert ls[4].text.startswith("함량 시험 결과 98.7%")


# --- 프롬프트·스키마: 근거 먼저, 소제목은 모델이 고르지 않음 -------------------------


def test_model_gets_the_whole_document_with_line_numbers_and_no_section_list():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE})
    service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    user = be.calls[0]["user"]
    assert all(f"L{ln.line_no} | {ln.text}" in user for ln in lines())  # 본문 전체
    assert "소제목 목록" not in user and "[S1]" not in user
    assert "25℃" not in user and "98.7%" not in be.calls[1]["user"]  # 다른 문서 본문이 섞이지 않음


def test_schema_asks_for_evidence_lines_before_the_summary_and_has_no_section_field():
    schema = F.focus_schema()["json_schema"]
    assert schema["strict"] is True and schema["schema"]["required"] == ["status", "evidence_lines", "answer_scope", "summary"]
    assert not any("section" in k or "quote" in k for k in schema["schema"]["properties"])
    assert F.PROMPT_VERSION == "document-focus-v2.1.1"


# --- v2.1: 소제목 경계 표시 -----------------------------------------------------


def test_boundary_markers_follow_the_parser_sections_and_carry_no_line_number():
    user = F.user_message(QUESTION, D1.title, lines())
    body = user.split("\n")[4:]
    markers = [b for b in body if b.startswith("=== 소제목:")]
    # 파서 소제목 그대로, 문서 순서대로, 소제목마다 한 번 (청크 둘로 나뉜 '4. 세부 결과'도 한 번)
    assert markers == ["=== 소제목: (문서 머리말) ===", "=== 소제목: 1. 목적 ===", "=== 소제목: 4. 세부 결과 ==="]
    assert not any(m.startswith("L") for m in markers)  # 표시 줄은 근거로 고를 수 없음
    # 각 근거 줄은 자기 소제목 표시 아래에 있음
    for ln in lines():
        before = [b for b in body[:body.index(f"L{ln.line_no} | {ln.text}")] if b.startswith("=== 소제목:")]
        assert before[-1] == F.boundary_marker(ln.section)
    assert "소제목 목록" not in user


def test_evidence_across_two_marked_sections_is_still_rejected():
    status, reason, *_ = _check(evidence_lines=[3, 5])  # '1. 목적' 줄 + '4. 세부 결과' 줄
    assert (status, reason) == (F.UNVERIFIED, "EVIDENCE_SPANS_SECTIONS")


def test_partial_answer_is_kept_as_partial_and_bad_scope_is_rejected():
    be = FakeBackend({D1.title: {**GOOD, "answer_scope": "PARTIAL"}, D2.title: NONE})
    a = service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)[0]
    assert (a.status, a.answer_scope, a.section_path) == (ANSWERED, "PARTIAL", "4. 세부 결과")
    assert _check(answer_scope="MAYBE")[:2] == (F.UNVERIFIED, "INVALID_OUTPUT")
    assert _check(answer_scope=None)[:2] == (F.UNVERIFIED, "INVALID_OUTPUT")


def test_a_document_whose_section_path_repeats_apart_fails_closed_before_any_call():
    d3 = doc(3, "경계 불명확 문서")
    chunks = (CorpusChunk(d3, 0, 1, 1, "1. 범위", "1. 범위\nA", "x"), CorpusChunk(d3, 1, 1, 1, "2. 결과", "2. 결과\nB", "x"),
              CorpusChunk(d3, 2, 2, 2, "1. 범위", "1. 범위\nC", "x"))
    be = FakeBackend({d3.title: GOOD})
    out = service(be).run(chunks, lambda r: [], QUESTION, [hit(d3, 1)], {ref(3).document_id})
    assert (out[0].status, out[0].reason, out[0].section_path, out[0].summary) == (UNAVAILABLE, "AMBIGUOUS_SECTIONS", None, None)
    assert be.calls == []


# --- 서비스: 문서별 독립 호출, 출력은 소제목 출처 + 요약 ----------------------------


def test_each_top5_document_gets_one_independent_call_and_the_section_comes_from_the_evidence():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE})
    out = service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert [f.document for f in out] == [h.document for h in HITS] and len(be.calls) == 2
    a, b = out
    assert (a.status, a.reason, a.section_path, a.page, a.summary) == (ANSWERED, None, "4. 세부 결과", 2, GOOD["summary"])
    assert a.evidence_text.startswith("함량 시험 결과 98.7%")  # 내부 전용 (시스템이 문서에서 뽑은 줄)
    assert (b.status, b.reason, b.summary, b.section_path) == (NO_EVIDENCE, "MODEL_NOT_FOUND", None, None)


def test_a_section_name_from_the_model_is_ignored_the_evidence_location_decides():
    raw = {**GOOD, "section_path": "1. 목적", "section_id": "S2"}  # 모델이 소제목을 지어내도 무시
    status, _, section, *_ = F.validate_focus(raw, lines(), PAGES[ref(1)])
    assert (status, section.section_path) == (ANSWERED, "4. 세부 결과")


def test_header_evidence_maps_to_the_document_header():
    raw = {"status": "FOUND", "evidence_lines": [1], "answer_scope": "FULL", "summary": "DOC-001 VR-0412 v1.0 제목 블록입니다."}
    status, reason, section, page, *_ = F.validate_focus(raw, lines(), PAGES[ref(1)])
    assert (status, reason, section.section_path, page) == (ANSWERED, None, None, 1)


def test_parallel_run_returns_the_same_result_in_hit_order():
    seq = service(FakeBackend({D1.title: GOOD, D2.title: NONE})).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    par = service(FakeBackend({D1.title: GOOD, D2.title: NONE}), max_parallel=5).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert [(f.document, f.status, f.section_path) for f in seq] == [(f.document, f.status, f.section_path) for f in par]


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
    return F.validate_focus({**GOOD, **changes}, lines(), PAGES[ref(1)])


def test_page_match_ignores_pdf_line_breaks_and_a_date_split_across_lines_is_supported():
    # 파서 페이지는 '기준\n95.0' 위치에서 끊겼고, 청크는 '2025-07-\n18'에서 끊김 → 글자·순서가 같으면 통과
    status, reason, section, page, *_ = _check(evidence_lines=[5, 6, 7], summary="함량 98.7%로 기준을 충족했고 승인일은 2025-07-18입니다.")
    assert (status, reason, page) == (ANSWERED, None, 2)


@pytest.mark.parametrize("changes, reason", [
    ({"evidence_lines": []}, "INVALID_EVIDENCE"),
    ({"evidence_lines": [99]}, "INVALID_EVIDENCE"),  # 없는 줄
    ({"evidence_lines": [5, 5]}, "INVALID_EVIDENCE"),
    ({"evidence_lines": ["5"]}, "INVALID_EVIDENCE"),
    ({"evidence_lines": [3, 5, 6, 7, 9, 1, 2]}, "INVALID_EVIDENCE"),  # 상한 초과
    ({"evidence_lines": [4]}, "HEADING_ONLY"),  # 제목 줄만 보고 고름
    ({"evidence_lines": [3, 5]}, "EVIDENCE_SPANS_SECTIONS"),  # 출처 소제목이 둘
    ({"summary": "함량 시험 결과는 99.7%입니다."}, "UNSUPPORTED_FACT"),  # 근거와 다른 숫자
    ({"summary": "함량 98.7%이며 Lot L-2507은 재시험이 없습니다."}, "UNSUPPORTED_FACT"),  # 같은 소제목이지만 근거 줄 밖
    ({"summary": "CHG-2507 변경의 함량은 98.7%입니다."}, "UNSUPPORTED_FACT"),  # 질문·다른 소제목의 값
    ({"summary": "함량 98.7%로 기준을 충족하므로 제출해도 됩니다."}, "JUDGMENT_EXPRESSION"),
    ({"summary": "x" * (F.MAX_SUMMARY + 1)}, "INVALID_SUMMARY"),
    ({"summary": "보관 조건과 장비 교정 이력 정리입니다."}, "LOW_OVERLAP"),
])
def test_invalid_outputs_are_unverified_and_never_shown(changes, reason):
    status, why, _, _, summary, _ = _check(**changes)
    assert (status, why, summary) == (F.UNVERIFIED, reason, None)


def test_evidence_not_in_the_pdf_page_text_is_rejected():
    status, reason, *_ = F.validate_focus(GOOD, lines(), [SimpleNamespace(page=2, text="다른 원문")])
    assert (status, reason) == (F.UNVERIFIED, "EVIDENCE_NOT_ON_PAGE")


def test_reporting_phrases_do_not_count_against_overlap_but_facts_are_still_checked():
    ok = _check(summary="함량 시험 결과 98.7%로 기준 95.0~105.0%를 충족했다고 기재되어 있습니다.")
    assert ok[:2] == (ANSWERED, None)
    bad = _check(summary="함량 시험 결과 98.8%로 기준을 충족했다고 기재되어 있습니다.")
    assert bad[:2] == (F.UNVERIFIED, "UNSUPPORTED_FACT")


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
    assert client.kw["response_format"] == F.focus_schema()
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
