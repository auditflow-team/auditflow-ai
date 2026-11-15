"""Document Focus v4 (문서 역할 + 요청 관련 요약 + 다중 출처) — 가짜 코퍼스·백엔드만. 모델·네트워크 호출 없음.

실험 브랜치 ``exp/focus-v4``. 확인: 스키마에 소제목·페이지 칸 없음 / 서버가 역할을 확인·낮추기만 함 / 불일치 안내는 원문 문자열만 /
참고 자료는 참고 문장만 / 빈 체크박스·예시·구버전·승인 대기 검사 / 출처는 서버가 문장별로 정함 / 외부 백엔드는 승인 없이 호출 안 함 /
동결 입력과 다르면 호출 안 함 / GPT·Qwen 어댑터가 같은 입력·스키마를 보냄 / 평가기 지표 분모.
"""

import json
from types import SimpleNamespace
import uuid

import pytest

from rag_focus_eval.v4 import backends_v4 as B
from rag_focus_eval.v4 import evaluate_v4 as E
from rag_focus_eval.v4 import focus_v4 as F
from rag_service.answer import ANSWERED, NO_EVIDENCE, UNAVAILABLE, Completion
from rag_service.document_focus import UNVERIFIED
from rag_step2.corpus import CorpusChunk, CorpusDocument, DocRef


def ref(n):
    return DocRef(uuid.UUID(int=n), "v1.0", f"{n:064x}")


def doc(n, title):
    return CorpusDocument(ref(n), f"DOC-{n:03d}", title, None, None, None)


def chunks_for(d, parts):
    """parts: [(section_path|None, page, text)] → CorpusChunk 목록 + 페이지 원문."""
    cs, pages = [], {}
    for i, (sec, page, text) in enumerate(parts):
        cs.append(CorpusChunk(d, i, page, page, sec, text, text))
        pages.setdefault(page, []).append(text)
    return cs, [SimpleNamespace(page=p, text="\n".join(t)) for p, t in sorted(pages.items())]


DA = doc(201, "P-01 Lot L-2507 제조기록서")
CA, PA = chunks_for(DA, [(None, 1, "DOC-201 | MBR-P01-2507 | v1.0\nP-01 Lot L-2507 제조기록서"),
                         ("3. 혼합 공정", 2, "3. 혼합 공정\n혼합 시간 목표 45분, 실제 51분."),
                         ("4. 포장", 3, "4. 포장\n포장 수량 1200개.")])
DB = doc(202, "P-01 Lot L-2508 제조기록서")
CB, PB = chunks_for(DB, [(None, 1, "DOC-202 | MBR-P01-2508 | v1.0\nP-01 Lot L-2508 제조기록서"),
                         ("3. 혼합 공정", 2, "3. 혼합 공정\n혼합 시간 목표 45분, 실제 47분.")])
DC = doc(203, "원자재 변경관리 절차")
CC, PC = chunks_for(DC, [(None, 1, "SOP-QA-021 | v3.1 | 승인\n현재 상태 구버전 · 2025-12-31 종료\n문서 효력일 2023-04-01")])
DD = doc(204, "CAPA 발행 및 효과성 확인 절차")
CD, PD = chunks_for(DD, [(None, 1, "SOP-QA-060 | CAPA 발행 및 효과성 확인 절차"),
                         ("4. 효과성", 2, "4. 효과성\n효과성 기준은 연속 3개 Lot 불일치 0건으로 정한다.")])
ALL_CHUNKS = (*CA, *CB, *CC, *CD)
PAGES = {ref(201): PA, ref(202): PB, ref(203): PC, ref(204): PD}
Q_MIX = "L-2507 배치의 혼합 시간 목표와 실제는 각각 몇 분이었나요?"


def lines_of(d):
    return F.build_lines(F.build_sections(ALL_CHUNKS, d.ref))


def raw(role, reqs=(), sents=(), scope="FULL", mismatch=("", "", 0), ident=([1], [])):
    return {"target": {"descriptor": "", "keys": []}, "document_identity": {"lines": list(ident[0]), "keys": list(ident[1])},
            "document_role": role, "mismatch": {"question_value": mismatch[0], "document_value": mismatch[1], "line": mismatch[2]},
            "requirements": [{"id": i, "text": t, "status": st, "evidence_lines": ls} for i, t, st, ls in reqs],
            "summary_sentences": [{"text": t, "kind": k, "requirement_ids": r, "evidence_lines": ls} for t, k, r, ls in sents],
            "answer_scope": scope}


MIX_OK = raw(F.TARGET_RECORD, [("R1", "혼합 시간 목표·실제", "FOUND", [4])],
             [("혼합 시간 목표는 45분, 실제는 51분입니다.", F.DIRECT, ["R1"], [4])])


# ----------------------------------------------------------------------------- 스키마·지문

def test_schema_has_roles_and_no_section_page_fields():
    s = F.focus_schema_v4()["json_schema"]["schema"]
    assert set(s["required"]) == {"target", "document_identity", "document_role", "mismatch", "requirements",
                                  "summary_sentences", "answer_scope"}
    assert s["properties"]["document_role"]["enum"] == list(F.ROLES)
    blob = json.dumps(s)
    assert "section" not in blob and "page" not in blob and "quote" not in blob
    assert s["properties"]["summary_sentences"]["items"]["properties"]["kind"]["enum"] == [F.DIRECT, F.REFERENCE]


def test_contract_and_prompt_hash_are_deterministic():
    assert F.contract_fingerprint() == F.contract_fingerprint()
    a = F.prompt_sha256("s", "u", {"x": 1})
    assert a == F.prompt_sha256("s", "u", {"x": 1}) and a != F.prompt_sha256("s", "u2", {"x": 1})


def test_user_message_numbers_lines_and_marks_sections():
    msg = F.user_message_v4(Q_MIX, DA.title, lines_of(DA))
    assert "L4 | 혼합 시간 목표 45분, 실제 51분." in msg and "=== 소제목: 3. 혼합 공정 ===" in msg
    assert msg.endswith(F.REMINDER)


# ----------------------------------------------------------------------------- 역할별 검증

def test_target_record_answered_with_per_sentence_sources():
    v = F.validate_focus_v4(MIX_OK, lines_of(DA), PA, Q_MIX)
    assert (v.status, v.role, v.scope) == (ANSWERED, F.TARGET_RECORD, "FULL")
    assert v.sentences[0].sources == (F.Source("3. 혼합 공정", 2),)
    assert v.sources == (F.Source("3. 혼합 공정", 2),)


def test_multiple_sections_become_multiple_sources_in_document_order():
    r = raw(F.TARGET_RECORD, [("R1", "혼합 시간", "FOUND", [4]), ("R2", "포장 수량", "FOUND", [6])],
            [("포장 수량은 1200개입니다.", F.DIRECT, ["R2"], [6]), ("혼합 시간 목표는 45분, 실제는 51분입니다.", F.DIRECT, ["R1"], [4])])
    v = F.validate_focus_v4(r, lines_of(DA), PA, "L-2507 혼합 시간과 포장 수량은?")
    assert v.status == ANSWERED
    assert v.sources == (F.Source("3. 혼합 공정", 2), F.Source("4. 포장", 3))
    assert [s.sources for s in v.sentences] == [(F.Source("4. 포장", 3),), (F.Source("3. 혼합 공정", 2),)]


def test_server_code_mismatch_overrides_model_target_record():
    r = raw(F.TARGET_RECORD, [("R1", "혼합 시간", "FOUND", [4])], [("혼합 시간 목표는 45분, 실제는 47분입니다.", F.DIRECT, ["R1"], [4])])
    v = F.validate_focus_v4(r, lines_of(DB), PB, Q_MIX)
    assert (v.status, v.role, v.reason) == (ANSWERED, F.TARGET_MISMATCH, "SERVER_CODE_MISMATCH")
    assert "L-2508" in v.summary and "L-2507" in v.summary and "47" not in v.summary  # 내용 요약 없음
    assert v.sentences == () and v.role_sources and v.sources == ()


def test_model_mismatch_confirmed_uses_literal_values_only():
    q = "혼합 시간 편차 CAPA의 효과성 기준은?"
    r = raw(F.TARGET_MISMATCH, scope="NOT_FOUND", mismatch=("혼합 시간 편차", "CAPA 발행 및 효과성 확인 절차", 1))
    v = F.validate_focus_v4(r, lines_of(DD), PD, q)
    assert (v.status, v.role) == (ANSWERED, F.TARGET_MISMATCH)
    assert v.summary == F.mismatch_note("혼합 시간 편차", "CAPA 발행 및 효과성 확인 절차")
    assert v.role_sources == (F.Source(None, 1),)


@pytest.mark.parametrize("mm", [("혼합 시간 편차", "지어낸 문서 대상", 1),  # 문서 줄에 없음
                                ("질문에 없는 표현", "CAPA 발행 및 효과성 확인 절차", 1),  # 질문에 없음
                                ("효과성", "CAPA 발행 및 효과성 확인 절차", 1)])  # 질문 대상 표현이 문서에도 있음 → 다름 미확인
def test_model_mismatch_unconfirmed_is_hold(mm):
    v = F.validate_focus_v4(raw(F.TARGET_MISMATCH, scope="NOT_FOUND", mismatch=mm), lines_of(DD), PD, "혼합 시간 편차 CAPA의 효과성 기준은?")
    assert (v.status, v.role, v.reason) == (F.HOLD, F.REVIEW_REQUIRED, "MISMATCH_UNCONFIRMED")
    assert F.display_message(v) == F.HOLD_MESSAGE


def test_insufficient_evidence_message_and_no_sources():
    v = F.validate_focus_v4(raw(F.INSUFFICIENT_EVIDENCE, scope="NOT_FOUND"), lines_of(DD), PD, "혼합 시간 편차 CAPA의 효과성 기준은?")
    assert (v.status, v.role, v.sources, v.role_sources) == (NO_EVIDENCE, F.INSUFFICIENT_EVIDENCE, (), ())
    assert F.display_message(v) == "이 문서에서 요청과 관련된 근거를 확인하지 못했습니다."


def test_reference_summary_marked_and_partial():
    q = "라벨 불일치 CAPA 효과성 기준은?"
    r = raw(F.SUPPORTING_REFERENCE, [("R1", "효과성 기준", "FOUND", [3])],
            [("절차는 효과성 기준을 연속 3개 Lot 불일치 0건으로 정한다.", F.REFERENCE, ["R1"], [3])])
    v = F.validate_focus_v4(r, lines_of(DD), PD, q)
    assert (v.status, v.role, v.scope) == (ANSWERED, F.SUPPORTING_REFERENCE, "PARTIAL")  # 참고 자료는 FULL 불가
    assert v.summary.startswith(F.REFERENCE_PREFIX)


def test_reference_document_cannot_have_direct_sentence():
    r = raw(F.SUPPORTING_REFERENCE, [("R1", "효과성 기준", "FOUND", [3])],
            [("효과성 기준은 연속 3개 Lot 불일치 0건이다.", F.DIRECT, ["R1"], [3])])
    assert F.validate_focus_v4(r, lines_of(DD), PD, "라벨 불일치 CAPA 효과성 기준은?").reason == "ROLE_KIND_MISMATCH"


def test_reference_sentence_cannot_claim_record():
    r = raw(F.SUPPORTING_REFERENCE, [("R1", "효과성 기준", "FOUND", [3])],
            [("효과성 기준 연속 3개 Lot 불일치 0건이 확인되었다.", F.REFERENCE, ["R1"], [3])])
    assert F.validate_focus_v4(r, lines_of(DD), PD, "라벨 불일치 CAPA 효과성 기준은?").reason == "REFERENCE_AS_RECORD"


def test_target_record_without_question_code_is_downgraded():
    q = "L-2999 배치의 혼합 시간 목표와 실제는?"  # 문서에 L-2999 없음, 같은 계열 L-2507은 있음 → 서버 불일치
    v = F.validate_focus_v4(MIX_OK, lines_of(DA), PA, q)
    assert v.role == F.TARGET_MISMATCH
    q2 = "RM-99 투입 배치의 혼합 시간 목표와 실제는?"  # 같은 계열 코드 없음 → 불일치 확정 불가, 대상 확인 필요로 낮춤
    v2 = F.validate_focus_v4(MIX_OK, lines_of(DA), PA, q2)
    assert (v2.status, v2.role, v2.scope) == (ANSWERED, F.REVIEW_REQUIRED, "PARTIAL")
    assert v2.detail["downgrade"].startswith("TARGET_KEY_ABSENT")


def test_superseded_document_for_current_question_is_version_mismatch():
    r = raw(F.TARGET_RECORD, [("R1", "시행일", "FOUND", [3])], [("문서 효력일은 2023-04-01입니다.", F.DIRECT, ["R1"], [3])])
    v = F.validate_focus_v4(r, lines_of(DC), PC, "원자재 변경관리 절차의 현행본은 언제부터 시행됐나요?")
    assert (v.role, v.reason) == (F.TARGET_MISMATCH, "SERVER_SUPERSEDED_VERSION")
    assert "구버전" in v.summary and "2023-04-01" not in v.summary


def test_superseded_document_called_current_is_blocked():
    r = raw(F.TARGET_RECORD, [("R1", "효력일", "FOUND", [2, 3])],
            [("현행 문서 효력일은 2023-04-01이고 현재 상태는 2025-12-31 종료입니다.", F.DIRECT, ["R1"], [2, 3])])
    v = F.validate_focus_v4(r, lines_of(DC), PC, "원자재 변경관리 절차의 효력일은?")
    assert (v.status, v.reason) == (UNVERIFIED, "SUPERSEDED_AS_CURRENT")


def test_inherited_v3_rules_still_apply():
    bad_link = raw(F.TARGET_RECORD, [("R1", "혼합", "FOUND", [4])], [("포장 수량은 1200개입니다.", F.DIRECT, ["R1"], [6])])
    assert F.validate_focus_v4(bad_link, lines_of(DA), PA, Q_MIX).reason == "LINK_MISMATCH"
    heading = raw(F.TARGET_RECORD, [("R1", "혼합", "FOUND", [3])], [("혼합 공정입니다.", F.DIRECT, ["R1"], [3])])
    assert F.validate_focus_v4(heading, lines_of(DA), PA, Q_MIX).reason == "HEADING_ONLY"
    made_up = raw(F.TARGET_RECORD, [("R1", "혼합", "FOUND", [4])], [("혼합 시간 목표는 40분입니다.", F.DIRECT, ["R1"], [4])])
    assert F.validate_focus_v4(made_up, lines_of(DA), PA, Q_MIX).reason == "UNSUPPORTED_FACT"
    assert F.validate_focus_v4({"document_role": "X"}, lines_of(DA), PA, Q_MIX).reason == "INVALID_OUTPUT"


def test_model_review_required_with_facts_shows_facts_without_full():
    r = raw(F.REVIEW_REQUIRED, [("R1", "혼합", "FOUND", [4])], [("혼합 시간 목표는 45분, 실제는 51분입니다.", F.DIRECT, ["R1"], [4])])
    v = F.validate_focus_v4(r, lines_of(DA), PA, Q_MIX)
    assert (v.status, v.role, v.scope) == (ANSWERED, F.REVIEW_REQUIRED, "PARTIAL")
    v2 = F.validate_focus_v4(raw(F.REVIEW_REQUIRED, scope="NOT_FOUND"), lines_of(DA), PA, Q_MIX)
    assert (v2.status, v2.reason) == (F.HOLD, "MODEL_REVIEW_NO_FACTS")


# ----------------------------------------------------------------------------- v4 추가 문장 검사 (직접)

def L(text, n=1, sec="s"):
    return F.Line(n, SimpleNamespace(section_path=sec, label=sec), text, False)


def test_checkbox_unmarked():
    ev = [L("독립 판정 조치 수행자와 분리된 검토 및 QA 결정 □ 적합 □ 추가 확인")]
    c = F.extra_checks("독립 판정 상태는 적합입니다.", ev, ev, "효과성 판정은?", superseded=None)
    assert (c.ok, c.reason) == (False, "CHECKBOX_UNMARKED")
    assert F.extra_checks("독립 판정란에는 적합·추가 확인 선택지가 표시되지 않았습니다.", ev, ev, "효과성 판정은?", superseded=None).ok
    checked = [L("독립 판정 ■ 적합 □ 추가 확인")]
    assert F.extra_checks("독립 판정은 적합입니다.", checked, checked, "효과성 판정은?", superseded=None).ok


def test_checkbox_after_item_form():
    ev = [L("라인 클리어런스 확인: 자재명·코드·Lot 대조 □ / QA 시작 허용 □")]
    c = F.extra_checks("QA 시작 허용이 확인되었습니다.", ev, ev, "배치 시작 전 확인은?", superseded=None)
    assert c.reason == "CHECKBOX_UNMARKED"


def test_example_marker_dropped_in_procedure_unless_question_asks_example():
    ev = [L("예시 일정은 변경안 QA 승인 2025-07-18, 시험계획 승인 2025-07-22이다.")]
    kw = {"superseded": None, "procedure_doc": True}
    c = F.extra_checks("변경안 QA 승인일은 2025-07-18입니다.", ev, ev, "변경은 언제 승인됐나요?", **kw)
    assert c.reason == "EXAMPLE_MARKER_DROPPED"
    assert F.extra_checks("예시 일정에서 변경안 QA 승인은 2025-07-18입니다.", ev, ev, "변경은 언제 승인됐나요?", **kw).ok
    assert F.extra_checks("변경안 QA 승인은 2025-07-18입니다.", ev, ev, "절차서 예시에서 승인일은?", **kw).ok


# 실제 과차단 회귀 (v3 저장 응답 오프라인 재검증에서 발견, Claude 평가 PASS였던 Gold 문서)
def test_record_document_example_wording_is_not_blocked():  # G105 DOC-095·G098 DOC-083: 합성 기록은 실제 값에도 '예시'를 붙임
    ev = [L("수분 NMT 0.50% 0.22% 이 Lot의 예시값")]
    assert F.extra_checks("수분은 0.22%였습니다.", ev, ev, "L-2508 성적서 수분 결과는?", superseded=None, procedure_doc=False).ok


def test_checkbox_substring_or_option_list_is_not_a_result():  # G101 DOC-101 '확인표', G087 DOC-088 '중 하나로'
    ev = [L("조치 실행 승인된 개정본·교육·시스템 변경 기록 □ 확인 □ 미확인")]
    assert F.extra_checks("효과성 증거 확인표에는 조치 실행이 포함되며, 판정 상태를 함께 기록한다.", ev, ev, "효과성은?", superseded=None).ok
    ev2 = [L("효과성 판정란: □ 효과 확인 □ 추가 모니터링 □ 효과 미확인")]
    assert F.extra_checks("판정은 효과 확인, 추가 모니터링, 효과 미확인 중 하나로 기록합니다.", ev2, ev2, "효과성은?", superseded=None).ok
    assert F.extra_checks("판정 결과는 효과 확인입니다.", ev2, ev2, "효과성은?", superseded=None).reason == "CHECKBOX_UNMARKED"


def test_superseded_sentence_that_says_previous_is_not_blocked():  # G088#1 DOC-001
    ev = [L("현재 상태 구버전 · 2025-12-31 종료")]
    sup = ("구버전", ev[0])
    assert F.extra_checks("이전 개정본은 2023-04-01부터 유효했고, 종료 후에는 현행 업무 지시로 사용하지 않는다.", ev, ev, "이전 개정본은?",
                          superseded=sup).ok
    assert F.extra_checks("현행 효력일은 2023-04-01입니다.", ev, ev, "효력일은?", superseded=sup).reason == "SUPERSEDED_AS_CURRENT"


def test_approval_pending_is_not_approval():
    ev = [L("QA 종결 승인 예정 2025-10-10, 서명 전")]
    c = F.extra_checks("QA 종결 승인일은 2025-10-10입니다.", ev, ev, "종결 승인일은?", superseded=None)
    assert c.reason == "APPROVAL_STATUS_MISMATCH"
    ok = [L("QA 종결 승인 2025-10-10")]
    assert F.extra_checks("QA 종결 승인일은 2025-10-10입니다.", ok, ok, "종결 승인일은?", superseded=None).ok


def test_server_rules_helpers():
    assert F.server_code_mismatch(Q_MIX, lines_of(DB))[:2] == ("L-2507", "L-2508")
    assert F.server_code_mismatch(Q_MIX, lines_of(DA)) is None
    assert F.superseded_marker(lines_of(DC))[0] == "구버전"
    assert F.superseded_marker(lines_of(DA)) is None


# ----------------------------------------------------------------------------- 서비스

class FakeBackend:
    """[TEST ONLY] 제목별로 정한 JSON을 돌려주고 받은 입력을 기록."""

    def __init__(self, replies, *, runs_locally=True, finish="stop"):
        self.replies, self.runs_locally, self.finish, self.model = replies, runs_locally, finish, "fake"
        self.calls = []

    def complete(self, system, user, schema):
        self.calls.append((system, user, schema))
        title = next(t for t in self.replies if f"문서: {t}" in user)
        return Completion(json.dumps(self.replies[title], ensure_ascii=False), self.finish, None, "fake", 100, 20)


def hit(d):
    return E.EvalHitV4(d.ref, d.title, d.doc_key)


def test_service_external_backend_blocked_without_approval():
    be = FakeBackend({DA.title: MIX_OK}, runs_locally=False)
    out = F.DocumentFocusServiceV4(be).run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA)], {ref(201).document_id})
    assert (out[0].status, out[0].reason, be.calls) == (UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED", [])


def test_service_refuses_when_prompt_not_frozen():
    be = FakeBackend({DA.title: MIX_OK})
    svc = F.DocumentFocusServiceV4(be, expected_prompts={("G1#1", DA.doc_key): "0" * 64})
    out = svc.run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA)], {ref(201).document_id}, item_id="G1#1")
    assert (out[0].status, out[0].reason, be.calls) == (UNAVAILABLE, "PROMPT_NOT_FROZEN", [])
    good = F.DocumentFocusServiceV4(be, expected_prompts={("G1#1", DA.doc_key): out[0].prompt_sha256})
    out2 = good.run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA)], {ref(201).document_id}, item_id="G1#1")
    assert out2[0].status == ANSWERED and len(be.calls) == 1


@pytest.mark.parametrize("finish", ["length", "context_overflow"])
def test_service_incomplete_output_is_unverified(finish):
    be = FakeBackend({DA.title: MIX_OK}, finish=finish)
    out = F.DocumentFocusServiceV4(be).run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA)], {ref(201).document_id})
    assert (out[0].status, out[0].reason, out[0].finish_reason) == (UNVERIFIED, "INCOMPLETE_OUTPUT", finish)


def test_service_outside_acl_not_called():
    be = FakeBackend({DA.title: MIX_OK})
    out = F.DocumentFocusServiceV4(be).run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA)], set())
    assert (out[0].reason, be.calls) == ("OUTSIDE_ACL", [])


# ----------------------------------------------------------------------------- 어댑터: GPT·Qwen에 같은 입력

class FakeOpenAI:
    def __init__(self):
        self.sent = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.sent = kw
        msg = SimpleNamespace(content="{}", refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")], model="gpt-x",
                               usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2))


def test_gpt_and_qwen_adapters_send_same_messages_and_schema(monkeypatch):
    from rag_service.openai_backend import OpenAIDocumentBackend
    fo = FakeOpenAI()
    gpt = OpenAIDocumentBackend("k", client=fo, max_output_tokens=B.GENERATION["max_output_tokens"])
    qwen = B.ExperimentOllamaBackend("http://127.0.0.1:11434")
    sent = {}
    monkeypatch.setattr(qwen._inner, "verify_local_model", lambda: "qwen3:8b")
    monkeypatch.setattr(qwen._inner, "_request", lambda m, p, body, t: sent.update(body) or
                        {"model": "qwen3:8b", "message": {"content": "{}"}, "done": True, "done_reason": "stop",
                         "prompt_eval_count": 100, "eval_count": 5})
    schema = F.focus_schema_v4()
    gpt.complete("SYS", "USER", schema)
    out = qwen.complete("SYS", "USER", schema)
    assert fo.sent["messages"] == sent["messages"]
    assert fo.sent["response_format"]["json_schema"]["schema"] == sent["format"]
    assert fo.sent["temperature"] == sent["options"]["temperature"] == 0
    assert fo.sent["max_completion_tokens"] == sent["options"]["num_predict"] == 1500
    assert sent["options"]["num_ctx"] == 16384 and sent["think"] is False
    assert out.finish_reason == "stop"


def test_qwen_context_overflow_flag(monkeypatch):
    qwen = B.ExperimentOllamaBackend("http://127.0.0.1:11434")
    monkeypatch.setattr(qwen._inner, "verify_local_model", lambda: "qwen3:8b")
    monkeypatch.setattr(qwen._inner, "_request", lambda *a: {"model": "qwen3:8b", "message": {"content": "{}"}, "done": True,
                                                            "done_reason": "stop", "prompt_eval_count": 15000, "eval_count": 5})
    assert qwen.complete("S", "U", F.focus_schema_v4()).finish_reason == "context_overflow"


# ----------------------------------------------------------------------------- 평가기

def row(item, doc, status, role=None, labelled=False, sources=(), gold=(), sentences=()):
    return {"item": item, "doc_key": doc, "status": status, "role": role, "labelled": labelled, "gold_corrected": list(gold),
            "gold_strict": list(gold), "gold_pages": [], "sources": [list(s) for s in sources], "role_sources": [],
            "sentences": list(sentences), "called": True, "input_tokens": 10, "output_tokens": 5, "latency_ms": 100.0,
            "finish_reason": "stop", "model_role": role, "answer_scope": None, "verdict": {}}


def test_outcome_mapping_and_role_metrics():
    labels = {("I#1", "A"): {"role": F.TARGET_RECORD, "confidence": "H"},
              ("I#1", "B"): {"role": F.TARGET_MISMATCH, "confidence": "H"},
              ("I#1", "C"): {"role": F.INSUFFICIENT_EVIDENCE, "confidence": "M"},
              ("I#1", "D"): {"role": F.TARGET_RECORD, "confidence": "L"}}
    rows = [row("I#1", "A", ANSWERED, F.TARGET_RECORD), row("I#1", "B", ANSWERED, F.TARGET_MISMATCH),
            row("I#1", "C", ANSWERED, F.SUPPORTING_REFERENCE), row("I#1", "D", UNVERIFIED)]
    m = E.role_metrics(rows, labels)
    assert m["ALL"]["role_accuracy"] == {"n": 2, "of": 4, "rate": 0.5}
    assert m["H"]["documents"] == 2 and m["HM"]["documents"] == 3
    assert m["ALL"]["mismatch_precision"]["rate"] == 1.0 and m["ALL"]["mismatch_recall"]["rate"] == 1.0
    assert m["ALL"]["proper_hold_rate"]["n"] == 0  # 근거 없음 라벨인데 참고 요약이 보임
    assert m["ALL"]["non_target_content_shown"] == {"n": 1, "of": 2, "rate": 0.5}
    assert m["ALL"]["over_hold_rate"] == {"n": 1, "of": 2, "rate": 0.5}  # D: 대상 기록인데 검증 차단
    assert m["ALL"]["blocked"] == 1


def test_source_metrics_gold_pairs():
    rows = [row("I#1", "A", ANSWERED, F.TARGET_RECORD, True, [("3. 혼합", 2), ("4. 포장", 3)], ["3. 혼합"],
                [{"sources": [["3. 혼합", 2]]}]),
            row("I#1", "B", ANSWERED, F.TARGET_MISMATCH, True, [], ["1. 목적"])]
    m = E.source_metrics(rows)
    assert m["source_section_recall_corrected"] == {"n": 1, "of": 2, "rate": 0.5}  # 불일치 안내는 내용 출처가 아님
    assert m["source_section_precision_mean"] == 0.5 and m["multi_section_docs"] == 1


def test_judge_metrics_counts_only_filled():
    j = [{"role": F.TARGET_RECORD, "label_role": F.TARGET_RECORD, "final": "PASS", "groundedness": "PASS", "identifier_accuracy": "PASS"},
         {"role": F.TARGET_RECORD, "label_role": F.TARGET_RECORD, "final": "FAIL", "groundedness": "FAIL", "identifier_accuracy": "PASS"},
         {"role": F.SUPPORTING_REFERENCE, "label_role": F.SUPPORTING_REFERENCE, "final": "REVIEW_REQUIRED"},
         {"role": F.SUPPORTING_REFERENCE, "final": "UNREVIEWED"}]
    m = E.judge_metrics(j, total_documents=190)
    assert m["judged"] == 3 and m["unreviewed"] == 1
    assert m["target_record_summary_accuracy"] == {"pass": 1, "evaluable": 2, "rate": 0.5, "review_required": 0, "judged": 2}
    assert m["reference_summary_accuracy"]["review_required"] == 1 and m["reference_summary_accuracy"]["evaluable"] == 0
    assert m["hallucination_docs"] == 1 and m["hallucination_rate_all_documents"]["of"] == 190


def test_v3_rows_mapped_without_roles():
    v3 = [{"candidate_id": "G1", "item_no": 1, "doc_key": "A", "status": "ANSWERED", "sources": [["s", 1]], "sentences": [{"text": "t"}]},
          {"candidate_id": "G1", "item_no": 1, "doc_key": "B", "status": "NO_EVIDENCE", "sources": [], "sentences": []},
          {"candidate_id": "G1", "item_no": 1, "doc_key": "C", "status": "UNVERIFIED", "sources": [], "sentences": []}]
    out = E.v3_rows_as_v4(v3)
    assert [E.outcome(r) for r in out] == [F.TARGET_RECORD, F.INSUFFICIENT_EVIDENCE, E.BLOCKED]


def test_compare_refuses_different_contract():
    a = {"meta": {"label": "a", "contract": "x", "input_sha256": "i", "corpus_fingerprint": "c", "labels_sha256": "l",
                  "frozen_prompts_sha256": "p"}, "metrics": {"roles": {"HM": {}}}, "rows": []}
    b = {**a, "meta": {**a["meta"], "label": "b", "contract": "y"}}
    with pytest.raises(ValueError):
        E.compare_runs(a, b)
    assert E.compare_runs(a, {**a, "meta": {**a["meta"], "label": "b"}})["documents_compared"] == 0
