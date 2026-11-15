"""Document Focus v3 (요구사항별 근거 탐색 → 서버가 소제목·페이지 결정 → 문장별 근거 검증) — 가짜 코퍼스·백엔드만. 호출 없음.

PROPOSED, 백업 브랜치 ``backup/gpt-document-focus-v3``. 확인: 모델 스키마에 소제목·페이지·근거 원문 칸이 없음, 출처는 서버가 근거 줄로 정함(복수),
문장마다 연결된 근거만으로 숫자·라벨·표 열·낱말을 검사, 범위(FULL/PARTIAL)는 서버가 다시 정함, 외부 백엔드는 승인 없이 호출 안 함.
"""

import json
from types import SimpleNamespace
import uuid

import pytest

from rag_service import document_focus as F
from rag_service.answer import ANSWERED, NO_EVIDENCE, UNAVAILABLE, Completion
from rag_service.focus_checks import column_map, content_words, header_line
from rag_service.openai_backend import DEFAULT_MAX_OUTPUT_TOKENS, DEFAULT_MODEL, OpenAIDocumentBackend, openai_backend_from_env
from rag_step2.corpus import CorpusChunk, CorpusDocument, DocRef


def ref(n, version="v1.0"):
    return DocRef(uuid.UUID(int=n), version, f"{n:064x}")


def doc(n, title, version="v1.0"):
    return CorpusDocument(ref(n, version), f"DOC-{n:03d}", title, None, None, None)


D1, D2 = doc(1, "원자재 변경 Validation Report"), doc(2, "Stability 보고서")
# 줄 번호: L1 머리말 | L2 '1. 목적'(제목) L3 | L4 '4. 세부 결과'(제목) L5 L6·L7(줄바꿈으로 끊긴 날짜) | L8(제목 반복) L9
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
PAGES = {ref(1): [SimpleNamespace(page=1, text=T1[0] + "\n" + T1[1]),
                  SimpleNamespace(page=2, text="4. 세부 결과 함량 시험 결과 98.7%로 기준\n95.0~105.0%를 충족하였다. 승인일은 2025-07-18이다.\n"
                                               "4. 세부 결과\n추가 표: Lot L-2507 재시험 없음.")],
         ref(2): [SimpleNamespace(page=1, text="1. 시험 조건\n25℃/60%RH 장기 보관 12개월.")]}
QUESTION = "CHG-2507 Validation 함량 시험 결과는 얼마였나요?"


def hit(d, rank):
    return SimpleNamespace(document=d.ref, title=d.title, snippet="", page=1, relevance_score=1.0 / rank, rank=rank)


HITS = [hit(D1, 1), hit(D2, 2)]
ALLOWED = {ref(1).document_id, ref(2).document_id}


def answer(reqs, sents, scope="FULL"):
    return {"requirements": [{"id": i, "text": t, "status": st, "evidence_lines": ls} for i, t, st, ls in reqs],
            "summary_sentences": [{"text": t, "requirement_ids": r, "evidence_lines": ls} for t, r, ls in sents],
            "answer_scope": scope}


GOOD = answer([("R1", "함량 시험 결과", "FOUND", [5])],
              [("함량 시험 결과는 98.7%로 기준 95.0~105.0%를 충족했습니다.", ["R1"], [5])])
NONE = answer([("R1", "함량 시험 결과", "NOT_FOUND", [])], [], "NOT_FOUND")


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


def service(backend, **kw):
    return F.DocumentFocusService(backend, **kw)


def lines():
    return F.build_lines(F.build_sections(CHUNKS, ref(1)))


def check(raw, ls=None, pages=None, q=QUESTION):
    return F.validate_focus(raw, ls or lines(), pages or PAGES[ref(1)], q)


# --- 본문·경계 --------------------------------------------------------------------


def test_every_body_line_is_numbered_and_knows_its_real_section():
    ls = lines()
    assert [(ln.line_no, ln.section.label, ln.heading) for ln in ls] == [
        (1, F.HEADER_LABEL, False), (2, "1. 목적", True), (3, "1. 목적", False), (4, "4. 세부 결과", True),
        (5, "4. 세부 결과", False), (6, "4. 세부 결과", False), (7, "4. 세부 결과", False), (8, "4. 세부 결과", True),
        (9, "4. 세부 결과", False)]
    assert F.build_sections(CHUNKS, ref(1, version="v2.0")) == []


def test_model_gets_whole_document_with_markers_and_the_schema_has_no_section_page_or_quote():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE})
    service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    user = be.calls[0]["user"]
    assert all(f"L{ln.line_no} | {ln.text}" in user for ln in lines()) and "=== 소제목: 1. 목적 ===" in user
    assert "25℃" not in user and "98.7%" not in be.calls[1]["user"]  # 다른 문서 본문 없음
    blob = json.dumps(F.focus_schema(), ensure_ascii=False)
    assert not any(k in blob for k in ('"section', '"page', '"quote', '"evidence_text'))
    assert F.focus_schema()["json_schema"]["schema"]["required"] == ["requirements", "summary_sentences", "answer_scope"]
    assert F.PROMPT_VERSION == "document-focus-v3" and "외부 지식" in F.SYSTEM_PROMPT


# --- 출처: 서버가 근거 줄로 정함, 복수 허용 ------------------------------------------------


def test_single_source_answer():
    a = service(FakeBackend({D1.title: GOOD, D2.title: NONE})).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert (a[0].status, a[0].summary, a[0].answer_scope) == (ANSWERED, GOOD["summary_sentences"][0]["text"], "FULL")
    assert a[0].sources == (F.Source("4. 세부 결과", 2),) and (a[0].section_path, a[0].page) == ("4. 세부 결과", 2)
    assert (a[1].status, a[1].reason, a[1].sources) == (NO_EVIDENCE, "MODEL_NOT_FOUND", ())


def test_evidence_from_several_sections_gives_several_sources_in_document_order():
    raw = answer([("R1", "함량", "FOUND", [5]), ("R2", "문서 목적", "FOUND", [3])],
                 [("함량 시험 결과는 98.7%입니다.", ["R1"], [5]),
                  ("이 보고서는 CHG-2507 변경의 Validation 결과를 정리합니다.", ["R2"], [3])])
    v = check(raw, q="이 보고서의 목적과 함량 시험 결과는?")
    assert v.status == ANSWERED and v.sources == (F.Source("1. 목적", 1), F.Source("4. 세부 결과", 2))
    assert v.scope == "FULL"


def test_a_section_or_page_from_the_model_is_ignored():
    raw = {**GOOD, "section_path": "1. 목적", "page": 1}
    assert check(raw).sources == (F.Source("4. 세부 결과", 2),)


def test_header_evidence_maps_to_the_document_header():
    raw = answer([("R1", "문서 정보", "FOUND", [1])], [("DOC-001 VR-0412 v1.0 제목 블록입니다.", ["R1"], [1])])
    v = check(raw, q="문서 정보는?")
    assert (v.status, v.sources) == (ANSWERED, (F.Source(None, 1),))


# --- 범위: 서버가 다시 정함 -----------------------------------------------------------


def test_model_full_with_an_unfound_requirement_becomes_partial_and_is_flagged():
    raw = answer([("R1", "함량", "FOUND", [5]), ("R2", "Lot 재시험 사유", "NOT_FOUND", [])],
                 [("함량 시험 결과는 98.7%입니다.", ["R1"], [5])], "FULL")
    v = check(raw)
    assert (v.status, v.scope, v.detail["scope_overclaim"]) == (ANSWERED, "PARTIAL", True)


def test_found_requirement_not_used_by_any_sentence_is_partial():
    raw = answer([("R1", "함량", "FOUND", [5]), ("R2", "승인일", "FOUND", [6, 7])],
                 [("함량 시험 결과는 98.7%입니다.", ["R1"], [5])], "FULL")
    assert check(raw).scope == "PARTIAL"


def test_not_found_and_review_required_show_nothing():
    assert check(NONE).status == NO_EVIDENCE
    rr = answer([("R1", "함량", "REVIEW_REQUIRED", [5])], [], "REVIEW_REQUIRED")
    assert (check(rr).status, check(rr).reason) == (F.UNVERIFIED, "MODEL_REVIEW_REQUIRED")


# --- 구조 검증 -----------------------------------------------------------------------


@pytest.mark.parametrize("raw, reason", [
    ({"requirements": [], "summary_sentences": [{"text": "x", "requirement_ids": ["R1"], "evidence_lines": [5]}],
      "answer_scope": "FULL"}, "INVALID_REQUIREMENTS"),
    (answer([("R1", "a", "FOUND", [])], [("함량 98.7%", ["R1"], [5])]), "INVALID_REQUIREMENTS"),  # FOUND인데 근거 없음
    (answer([("R1", "a", "NOT_FOUND", [5])], [("함량 98.7%", ["R1"], [5])]), "INVALID_REQUIREMENTS"),  # NOT_FOUND인데 근거
    (answer([("R1", "a", "FOUND", [99])], [("함량 98.7%", ["R1"], [99])]), "INVALID_REQUIREMENTS"),  # 없는 줄
    (answer([("R1", "a", "FOUND", [5]), ("R1", "b", "FOUND", [3])], [("함량 98.7%", ["R1"], [5])]), "INVALID_REQUIREMENTS"),
    (answer([("R1", "a", "FOUND", [5])], [("함량 98.7%", ["R9"], [5])]), "LINK_MISMATCH"),  # 없는 요구사항
    (answer([("R1", "a", "FOUND", [5])], [("함량 98.7%", ["R1"], [3])]), "LINK_MISMATCH"),  # 요구사항 근거 밖 줄
    (answer([("R1", "a", "FOUND", [5]), ("R2", "b", "NOT_FOUND", [])], [("함량 98.7%", ["R2"], [5])]), "LINK_MISMATCH"),
    (answer([("R1", "a", "FOUND", [4])], [("4. 세부 결과입니다.", ["R1"], [4])]), "HEADING_ONLY"),
    ({"requirements": [], "summary_sentences": [], "answer_scope": "MAYBE"}, "INVALID_OUTPUT"),
])
def test_structural_problems_are_rejected(raw, reason):
    v = check(raw)
    assert (v.status, v.reason, v.summary, v.sources) == (F.UNVERIFIED, reason, None, ())


# --- 문장별 근거 검사 ----------------------------------------------------------------


def one(text, ev=(5,), q=QUESTION):
    return check(answer([("R1", "q", "FOUND", list(ev))], [(text, ["R1"], list(ev))]), q=q)


@pytest.mark.parametrize("text, ev, reason", [
    ("함량 시험 결과는 99.7%입니다.", (5,), "UNSUPPORTED_FACT"),  # 근거와 다른 값
    ("함량 시험 결과는 9%입니다.", (5,), "UNSUPPORTED_FACT"),  # '9'가 '98.7' 안에 있어도 낱말 경계로는 없음
    ("함량 98.7%이며 Lot L-2507은 재시험이 없습니다.", (5,), "UNSUPPORTED_FACT"),  # 같은 소제목이지만 연결 안 한 줄의 값
    ("CHG-2507 변경의 함량은 98.7%입니다.", (5,), "UNSUPPORTED_FACT"),  # 질문에만 있는 식별자
    ("함량 98.7%로 기준을 충족하므로 제출해도 됩니다.", (5,), "JUDGMENT_EXPRESSION"),
    ("함량 시험 결과는 98.7%입니다. 공급자 현장 실사와 교육 이수 내역도 함께 완료되었습니다.", (5,), "LOW_SUPPORT"),  # 지어낸 서술
])
def test_sentence_checks_block_unsupported_content(text, ev, reason):
    v = one(text, ev)
    assert (v.status, v.reason) == (F.UNVERIFIED, reason)


def test_a_date_split_across_two_linked_lines_is_supported():
    assert one("승인일은 2025-07-18입니다.", ev=(6, 7)).status == ANSWERED


def test_one_bad_sentence_withholds_the_whole_summary():
    raw = answer([("R1", "함량", "FOUND", [5]), ("R2", "승인일", "FOUND", [6, 7])],
                 [("함량 시험 결과는 98.7%입니다.", ["R1"], [5]), ("승인일은 2025-07-19입니다.", ["R2"], [6, 7])])
    v = check(raw)
    assert (v.status, v.reason, v.summary) == (F.UNVERIFIED, "UNSUPPORTED_FACT", None)


def test_evidence_not_in_the_pdf_page_text_is_rejected():
    assert check(GOOD, pages=[SimpleNamespace(page=2, text="다른 원문")]).reason == "EVIDENCE_NOT_ON_PAGE"


# --- 표: 머리글·열 대조, 질문 라벨 -----------------------------------------------------------


def _table(n, title, section, rows):
    d = CorpusDocument(ref(n), f"DOC-{n:03d}", title, None, None, None)
    text = "\n".join([section, *rows])
    chunks = (CorpusChunk(d, 0, 1, 1, None, f"{title} 머리말", "x"), CorpusChunk(d, 1, 2, 2, section, text, "x"))
    return F.build_lines(F.build_sections(chunks, d.ref)), [SimpleNamespace(page=1, text=f"{title} 머리말"), SimpleNamespace(page=2, text=text)]


STAB, STAB_PAGES = _table(50, "가속 안정성 보고서", "4. 세부 검토 항목 및 기록",
                          ["주차 시료 ID pH 함량 % 수분 %", "0 AC-2507-T00 6.2 100.1 1.4", "2 AC-2507-T02 6.3 99.0 1.7"])
PACK, PACK_PAGES = _table(51, "배치 기록 요약", "3. 기록 내용 및 데이터 표",
                          ["확인 구간 예시 항목 기록값(합성) 검토 기준", "포장 수량 정산 1,178 + 18 + 4 = 1,200 수량 완전성"])
ROW = next(ln.line_no for ln in STAB if ln.text.startswith("2 AC-2507"))
HEAD = next(ln.line_no for ln in STAB if ln.text.startswith("주차"))


def tcheck(text, q, ls=STAB, pages=STAB_PAGES, ev=None):
    ev = ev or [HEAD, ROW]
    return F.validate_focus(answer([("R1", "q", "FOUND", ev)], [(text, ["R1"], ev)]), ls, pages, q)


def test_column_map_aligns_the_numeric_run_with_the_rightmost_header_names():
    row = next(ln for ln in STAB if ln.line_no == ROW)
    assert header_line(row, STAB).line_no == HEAD
    assert column_map(row, header_line(row, STAB)) == {"pH": "6.3", "함량": "99.0", "수분": "1.7"}


def test_table_values_with_their_header_pass():
    assert tcheck("2주차 함량은 99.0%, 수분은 1.7%였습니다.", "가속 2주차 함량과 수분은?").status == ANSWERED


def test_swapped_columns_are_rejected():
    v = tcheck("2주차 함량은 1.7%, 수분은 99.0%였습니다.", "가속 2주차 함량과 수분은?")
    assert (v.status, v.reason) == (F.UNVERIFIED, "COLUMN_MISMATCH")


def test_label_taken_from_the_question_and_put_on_evidence_numbers_is_rejected():
    row = next(ln.line_no for ln in PACK if ln.text.startswith("포장 수량"))
    v = tcheck("포장 수량은 양품 1,178개, 불량 18개, 잔량 4개로 정산됐습니다.", "포장 단계 양품·불량·잔량은 각각 몇 개?",
               PACK, PACK_PAGES, [row])
    assert (v.status, v.reason) == (F.UNVERIFIED, "QUESTION_LABEL")
    ok = tcheck("포장 수량 정산은 1,178 + 18 + 4 = 1,200으로 기록되어 있습니다.", "포장 단계 양품·불량·잔량은?", PACK, PACK_PAGES, [row])
    assert ok.status == ANSWERED


def test_content_words_strip_particles_and_endings():
    assert content_words("실측값은 0.18%였습니다, 정산됐다, 추가 기준 내였고") == ["실측값", "정산", "추가", "기준"]


# --- 서비스: 순서·병렬·외부 전송·ACL·오류 ------------------------------------------------------


def test_each_top5_document_gets_one_independent_call_and_order_is_kept():
    be = FakeBackend({D1.title: GOOD, D2.title: NONE})
    out = service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert [f.document for f in out] == [h.document for h in HITS] and len(be.calls) == 2
    par = service(FakeBackend({D1.title: GOOD, D2.title: NONE}), max_parallel=5).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert [(f.status, f.sources) for f in out] == [(f.status, f.sources) for f in par]


def test_external_backend_is_never_called_without_the_approval_switch():
    be = FakeBackend({D1.title: GOOD, D2.title: GOOD}, runs_locally=False)
    out = service(be).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)
    assert be.calls == [] and {(f.status, f.reason) for f in out} == {(UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED")}
    be2 = FakeBackend({D1.title: GOOD, D2.title: NONE}, runs_locally=False)
    assert service(be2, external_transfer_approved=True).run(CHUNKS, PAGES.get, QUESTION, HITS, ALLOWED)[0].status == ANSWERED


@pytest.mark.parametrize("env, expected", [({}, False), ({F.EXTERNAL_DOC_TRANSFER_ENV: "yes"}, False),
                                           ({F.EXTERNAL_DOC_TRANSFER_ENV: " approved "}, True)])
def test_approval_switch_is_exact(env, expected):
    assert F.external_transfer_approved(env) is expected


def test_documents_outside_acl_or_with_another_version_or_ambiguous_sections_are_not_sent():
    be = FakeBackend({D1.title: GOOD, D2.title: GOOD})
    stale = SimpleNamespace(document=ref(1, version="v2.0"), title=D1.title, snippet="", page=1, relevance_score=1.0, rank=1)
    out = service(be).run(CHUNKS, PAGES.get, QUESTION, [stale, hit(D2, 2)], {ref(1).document_id})
    assert [(f.status, f.reason) for f in out] == [(UNAVAILABLE, "DOCUMENT_VERSION_MISMATCH"), (UNAVAILABLE, "OUTSIDE_ACL")]
    d3 = doc(3, "경계 불명확 문서")
    chunks = (CorpusChunk(d3, 0, 1, 1, "1. 범위", "1. 범위\nA", "x"), CorpusChunk(d3, 1, 1, 1, "2. 결과", "2. 결과\nB", "x"),
              CorpusChunk(d3, 2, 2, 2, "1. 범위", "1. 범위\nC", "x"))
    out = service(FakeBackend({d3.title: GOOD})).run(chunks, lambda r: [], QUESTION, [hit(d3, 1)], {ref(3).document_id})
    assert out[0].reason == "AMBIGUOUS_SECTIONS" and be.calls == []


def test_model_error_and_incomplete_output_never_show_a_summary():
    out = service(FakeBackend({}, error=TimeoutError("slow"))).run(CHUNKS, PAGES.get, QUESTION, HITS[:1], ALLOWED)
    assert (out[0].status, out[0].reason, out[0].summary) == (UNAVAILABLE, "MODEL_ERROR", None)
    out = service(FakeBackend({D1.title: GOOD}, finish="length")).run(CHUNKS, PAGES.get, QUESTION, HITS[:1], ALLOWED)
    assert (out[0].status, out[0].reason, out[0].summary) == (F.UNVERIFIED, "INCOMPLETE_OUTPUT", None)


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
    be = OpenAIDocumentBackend("unused", client=client)
    out = service(be, external_transfer_approved=True).run(CHUNKS, PAGES.get, QUESTION, HITS[:1], ALLOWED)
    assert out[0].status == ANSWERED and (out[0].input_tokens, out[0].output_tokens) == (2500, 120)
    assert client.kw["model"] == DEFAULT_MODEL == "gpt-5.4-mini" and client.kw["temperature"] == 0
    assert client.kw["max_completion_tokens"] == DEFAULT_MAX_OUTPUT_TOKENS == 1000
    assert client.kw["response_format"] == F.focus_schema() and be.runs_locally is False


def test_backend_selection_from_env_is_fail_closed():
    assert F.focus_service_from_env({}) is None
    assert F.focus_service_from_env({F.BACKEND_ENV: "openai"}) is None  # 키 없음
    assert F.focus_service_from_env({F.BACKEND_ENV: "ollama"}) is None  # 로컬 URL 없음
    assert F.focus_service_from_env({F.BACKEND_ENV: "gemini"}) is None
    assert openai_backend_from_env({}) is None


def test_ollama_selection_builds_a_local_backend_without_network():
    svc = F.focus_service_from_env({F.BACKEND_ENV: "ollama", "EVIDENCE_ANSWER_LOCAL_URL": "http://127.0.0.1:11434"})
    assert svc is not None and svc.backend_name == "ollama" and svc.transfer_allowed() is True and svc.max_parallel == 1


# --- v3.1 검증기 보정 (2026-11-15 실제 사전 평가 반영) ----------------------------------------


def test_v31_server_never_upgrades_a_model_partial_to_full():
    raw = answer([("R1", "함량", "FOUND", [5])], [("함량 시험 결과는 98.7%입니다.", ["R1"], [5])], "PARTIAL")
    v = check(raw)
    assert (v.status, v.scope) == (ANSWERED, "PARTIAL") and F.VALIDATOR_VERSION == "focus-validator-v3.1"


def test_v31_requirement_ids_match_case_insensitively_but_duplicates_still_fail():
    raw = answer([("r1", "함량", "FOUND", [5])], [("함량 시험 결과는 98.7%입니다.", ["R1"], [5])])
    assert check(raw).status == ANSWERED
    dup = answer([("R1", "a", "FOUND", [5]), ("r1", "b", "FOUND", [3])], [("함량 98.7%", ["R1"], [5])])
    assert check(dup).reason == "INVALID_REQUIREMENTS"


def test_v31_a_requirement_may_carry_up_to_15_lines_but_no_more():
    many = list(range(1, 10))  # 9줄 (v3은 8줄 상한)
    raw = answer([("R1", "문서 전체", "FOUND", many)], [("함량 시험 결과는 98.7%입니다.", ["R1"], [5])])
    assert check(raw).status == ANSWERED
    too_many = answer([("R1", "x", "FOUND", list(range(1, 10)) * 2)], [("함량 98.7%", ["R1"], [5])])
    assert check(too_many).reason == "INVALID_REQUIREMENTS"


def test_v31_the_evidence_section_name_counts_as_support():
    # '세부'는 소제목 이름 '4. 세부 결과'에만 있음 — 근거 줄 본문에 없는 낱말이어도 문맥으로 인정
    assert one("세부 결과의 함량 시험 결과는 98.7%입니다.").status == ANSWERED
    # 단, 숫자는 근거 줄에서만: 소제목 번호 '4'를 사실처럼 쓰면 차단
    assert one("4. 세부 결과의 함량 시험 결과는 98.7%입니다.").reason == "UNSUPPORTED_FACT"
