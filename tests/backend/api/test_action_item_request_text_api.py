"""STEP 5·9 (PROPOSED): request_text 저장·조회·수정, 확정 전 검증 게이트, v2 추출 결과의 request_text — 실제 PostgreSQL 필요 (TEST_DATABASE_URL).

가짜 LLM만 씁니다 (실제 API 호출 없음). 기존 확정·배정 결과가 바뀌지 않는지도 확인합니다.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.action_items.assignment import resolve_assignment
from app.action_items.extraction import PROMPT_VERSION, ExtractionError, LlmActionItem, LlmExtraction
from app.api.audit_requests import get_llm
from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Auditor, DepartmentAssignment
from app.main import API_PREFIX, create_app
from scripts.seed_people import seed_people
from support_people import test_auditor

SCRIBE = {"X-Actor-Id": "scribe-1", "X-Actor-Role": "SCRIBE", "X-Actor-Department": "QA"}
SCOPE = {"product_code": "P-01", "lot_code": "L-2507", "change_number": "CHG-2507"}
ALL_FREE = {"unrestricted_scope_fields": []}


class FakeLLM:
    model = "fake-llm"

    def __init__(self, result=None, error=None):
        self.result, self.error, self.schemas = result, error, []

    def parse(self, system, user, schema):
        self.schemas.append(schema)
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def api(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_people(s)
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-12")
        s.add(sess)
        s.flush()
        auditor = Auditor(audit_session_id=sess.id, code="A", name="감사관 A")
        s.add(auditor)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 Validation Report")
        s.add(req)
        s.flush()
        ids = {"session": sess.id, "request": req.id, "auditor": auditor.auditor_id}
    app = create_app()
    return app, TestClient(app, raise_server_exceptions=False), migrated_db, ids


def _draft(engine, ids, codes=("VALIDATION",), **kw) -> str:
    with Session(engine) as s, s.begin():
        item = ActionItem(audit_session_id=ids["session"], audit_request_id=ids["request"], title="VR", source="LLM",
                          status="DRAFT", evidence_type_codes=list(codes), **{**SCOPE, **kw})  # fmt: skip
        s.add(item)
        s.flush()
        return str(item.id)


def _events(engine, kind):
    with Session(engine) as s:
        return [e.payload for e in s.scalars(select(AuditEvent).where(AuditEvent.event_type == kind).order_by(AuditEvent.id))]


def _get(engine, item_id) -> ActionItem:
    with Session(engine) as s:
        it = s.get(ActionItem, uuid.UUID(item_id))
        s.expunge(it)
        return it


# --- 마이그레이션·조회 ---------------------------------------------------------


def test_column_is_nullable_text_and_existing_rows_stay_null(api):
    _, client, engine, ids = api
    cols = {c["name"]: c for c in inspect(engine).get_columns("action_items")}
    assert cols["request_text"]["nullable"] is True and "TEXT" in str(cols["request_text"]["type"]).upper()
    item_id = _draft(engine, ids)
    one = client.get(f"{API_PREFIX}/action-items/{item_id}", headers=SCRIBE).json()
    assert "request_text" in one and one["request_text"] is None


def test_migration_downgrade_removes_column(alembic_config, migrated_db):
    from alembic import command

    command.downgrade(alembic_config, "8a3f2c6d1e57")
    assert "request_text" not in {c["name"] for c in inspect(migrated_db).get_columns("action_items")}
    command.upgrade(alembic_config, "head")
    assert "request_text" in {c["name"] for c in inspect(migrated_db).get_columns("action_items")}


# --- PATCH: 저장·수정·일관성 ----------------------------------------------------


def test_patch_sets_and_clears_request_text_with_audit_trail(api):
    _, client, engine, ids = api
    item_id = _draft(engine, ids)
    text = "P-01 Lot L-2507 CHG-2507 Validation Report를 보여주세요."
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"request_text": f"  {text}  "}, headers=SCRIBE)
    assert r.status_code == 200 and r.json()["request_text"] == text
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"request_text": "   "}, headers=SCRIBE)
    assert r.json()["request_text"] is None
    edits = _events(engine, "ACTION_ITEM_EDITED")
    assert edits[0] == {"before": {"request_text": None}, "after": {"request_text": text}}
    assert edits[1] == {"before": {"request_text": text}, "after": {"request_text": None}}


def test_scope_change_without_new_request_text_clears_the_stale_one(api):
    _, client, engine, ids = api
    item_id = _draft(engine, ids, request_text="CHG-2507 Validation Report를 보여주세요.")
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"change_number": "CHG-2601"}, headers=SCRIBE)
    assert r.status_code == 200 and r.json()["request_text"] is None
    [edit] = _events(engine, "ACTION_ITEM_EDITED")
    assert edit["after"] == {"change_number": "CHG-2601", "request_text": None}
    assert edit["request_text_cleared_because"] == ["change_number"]


def test_scope_and_request_text_changed_together_keeps_the_new_text(api):
    _, client, engine, ids = api
    item_id = _draft(engine, ids, request_text="CHG-2507 Validation Report를 보여주세요.")
    new = "P-01 Lot L-2507 CHG-2601 Validation Report를 보여주세요."
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"change_number": "CHG-2601", "request_text": new}, headers=SCRIBE)
    assert r.json()["request_text"] == new


def test_evidence_type_only_change_keeps_request_text(api):
    _, client, engine, ids = api
    item_id = _draft(engine, ids, codes=("DEVIATION",), request_text="CHG-2507 관련 Deviation도 있었나요?")
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"evidence_type_codes": ["DEVIATION", "CAPA"]}, headers=SCRIBE)
    assert r.json()["request_text"] == "CHG-2507 관련 Deviation도 있었나요?"


def test_request_text_too_long_is_422(api):
    _, client, engine, ids = api
    item_id = _draft(engine, ids)
    r = client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"request_text": "x" * 2001}, headers=SCRIBE)
    assert r.status_code == 422


# --- 확정 게이트 ---------------------------------------------------------------


def _confirm(client, item_id, free=()):
    return client.post(f"{API_PREFIX}/action-items/{item_id}/confirm", json={"unrestricted_scope_fields": list(free)}, headers=SCRIBE)


def _not_assigned(engine, item_id):
    it = _get(engine, item_id)
    with Session(engine) as s:
        rows = list(s.scalars(select(DepartmentAssignment).where(DepartmentAssignment.action_item_id == it.id)))
    return it.status == "DRAFT" and it.assignee_id is None and rows == []


def test_empty_evidence_type_is_blocked_on_the_server(api):
    """화면만 막던 빈 증빙 유형(기본 담당자 OTHER로 자동 배정되던 경로)을 서버에서도 막음."""
    _, client, engine, ids = api
    item_id = _draft(engine, ids, codes=())
    r = _confirm(client, item_id)
    err = r.json()["error"]
    assert (r.status_code, err["code"], err["details"]["reason"]) == (422, "VALIDATION_ERROR", "ACTION_ITEM_GATE")
    assert [f["code"] for f in err["details"]["findings"]] == ["EVIDENCE_TYPE_REQUIRED"]
    assert _not_assigned(engine, item_id) and _events(engine, "ACTION_ITEM_CONFIRMED") == []


@pytest.mark.parametrize("kw, code", [
    ({"product_code": "CHG-2507"}, "SCOPE_FIELD_FORMAT"),
    ({"change_number": "DEV-2507-03"}, "SCOPE_FIELD_FORMAT"),
    ({"lot_code": "L-2507, L-2508"}, "SCOPE_MULTI_VALUE"),
    ({"request_text": "CHG-2601 Validation Report를 보여주세요."}, "REQUEST_TEXT_SCOPE_MISMATCH"),
])
def test_invalid_scope_or_stale_request_text_blocks_confirm(api, kw, code):
    _, client, engine, ids = api
    item_id = _draft(engine, ids, **kw)
    r = _confirm(client, item_id)
    assert r.status_code == 422 and code in [f["code"] for f in r.json()["error"]["details"]["findings"]]
    assert _not_assigned(engine, item_id)


def test_fixing_the_draft_then_confirming_passes(api):
    _, client, engine, ids = api
    item_id = _draft(engine, ids, product_code="CHG-2507", change_number=None)
    assert _confirm(client, item_id).status_code == 422
    client.patch(f"{API_PREFIX}/action-items/{item_id}", json={"product_code": "P-01", "change_number": "CHG-2507"}, headers=SCRIBE)
    assert _confirm(client, item_id).status_code == 200


@pytest.mark.parametrize("codes", [("VALIDATION",), ("CHANGE_CONTROL",), ("MBR",), ("DEVIATION", "CAPA")])
def test_assignment_result_is_unchanged_for_valid_items(api, codes):
    """게이트는 배정 전에 검사만 함 — 배정 결과는 기존 resolve_assignment와 같아야 함."""
    _, client, engine, ids = api
    item_id = _draft(engine, ids, codes=codes)
    with Session(engine) as s:
        expected = resolve_assignment(s, list(codes))
    r = _confirm(client, item_id)
    assert r.status_code == 200
    body = r.json()
    assert (body["status"], body["department_codes"], body["assignee_id"], body["reviewer_id"]) == (
        "ASSIGNED", [expected["department_code"]], expected["assignee_id"], expected["reviewer_id"])


def test_manual_item_with_codes_still_confirms_and_unrestricted_scope_works(api):
    _, client, engine, ids = api
    r = client.post(f"{API_PREFIX}/action-items", json={"audit_request_id": str(ids["request"]), "evidence_type_codes": ["SOP"]}, headers=SCRIBE)
    item_id = r.json()["id"]
    assert r.json()["request_text"] is None
    r = _confirm(client, item_id, free=("product_code", "lot_code", "change_number"))
    assert r.status_code == 200 and r.json()["status"] == "ASSIGNED"


# --- v2 추출 결과의 request_text (STEP 9) ----------------------------------------


def _register(app, llm, ids, raw="CHG-2507 변경 승인 기록 보여줘. 관련 Deviation도 있었나요?"):
    app.dependency_overrides[get_llm] = lambda: llm
    c = TestClient(app, raise_server_exceptions=False)
    return c.post(f"{API_PREFIX}/audit-requests", headers=SCRIBE, json={
        "audit_session_id": str(ids["session"]), "auditor_id": str(ids["auditor"]), "raw_text": raw})


def _v2(*items):
    return LlmExtraction(items=[LlmActionItem(title=t, description=d, evidence_type_codes=list(codes), product_code=None, lot_code=None,
                                              change_number=chg) for t, d, codes, chg in items])


def test_single_item_gets_the_original_text_unchanged(api):
    app, _, engine, ids = api
    raw = "CHG-2507 변경 승인 기록 보여줘."
    llm = FakeLLM(_v2(("승인 기록", "CHG-2507 변경 승인 기록", ["CHANGE_CONTROL"], "CHG-2507")))
    r = _register(app, llm, ids, raw)
    body = r.json()
    assert r.status_code == 201 and llm.schemas == [LlmExtraction]  # v2 스키마 그대로, 추가 LLM 호출 없음
    # 프롬프트 버전: 추출 모듈의 현재 값이 응답에 그대로 기록됨 (STEP 10·11에서 v2.1 계열로 의도적으로 올림)
    assert body["extraction"]["prompt_version"] == PROMPT_VERSION and PROMPT_VERSION.startswith("action-item-extraction/v2")
    [item] = body["action_items"]
    assert item["request_text"] == raw  # 어미·마침표 그대로
    assert (item["evidence_type_codes"], item["change_number"]) == (["CHANGE_CONTROL"], "CHG-2507")  # v2 결과 그대로
    [ev] = _events(engine, "ACTION_ITEMS_EXTRACTED")
    assert ev["request_text_reasons"] == ["ORIGINAL_SINGLE"] and ev["request_text_method"].startswith("request-text/")


def test_two_items_get_their_own_sentence_with_v2_scope_added(api):
    app, _, engine, ids = api
    llm = FakeLLM(_v2(("승인 기록", "CHG-2507 변경 승인 기록 보여줘.", ["CHANGE_CONTROL"], "CHG-2507"),
                      ("Deviation", "관련 Deviation도 있었나요?", ["DEVIATION"], "CHG-2507")))
    body = _register(app, llm, ids).json()
    assert [i["request_text"] for i in body["action_items"]] == ["CHG-2507 변경 승인 기록 보여줘.", "CHG-2507 관련 Deviation도 있었나요?"]
    assert [i["evidence_type_codes"] for i in body["action_items"]] == [["CHANGE_CONTROL"], ["DEVIATION"]]


def test_department_split_keeps_count_and_both_parts_use_the_same_original(api):
    app, _, engine, ids = api
    raw = "CHG-2507 변경 승인 기록과 Validation Report를 함께 보여주세요."
    llm = FakeLLM(_v2(("승인 기록·VR", raw, ["CHANGE_CONTROL", "VALIDATION"], "CHG-2507")))
    items = _register(app, llm, ids, raw).json()["action_items"]
    assert [i["evidence_type_codes"] for i in items] == [["CHANGE_CONTROL"], ["VALIDATION"]]  # 기존 부서 분리 그대로
    assert [i["request_text"] for i in items] == [raw, raw]


def test_exact_nonoverlapping_clauses_preserve_common_scope_and_request(api):
    # Contract: a unique, verifiable original clause may be used. A full shared
    # sentence must never be copied into two unrelated queries.
    app, _, engine, ids = api
    raw = "CHG-2507 Validation Report와 Stability 자료를 보여주세요."
    llm = FakeLLM(_v2(("VR", "Validation Report", ["VALIDATION"], "CHG-2507"),
                      ("STB", "Stability 자료", ["STABILITY"], "CHG-2507")))
    body = _register(app, llm, ids, raw).json()
    assert [i["request_text"] for i in body["action_items"]] == [
        "CHG-2507 Validation Report 보여주세요.", "CHG-2507 Stability 자료 보여주세요."]
    assert [i["change_number"] for i in body["action_items"]] == ["CHG-2507", "CHG-2507"]
    assert [i["evidence_type_codes"] for i in body["action_items"]] == [["VALIDATION"], ["STABILITY"]]
    [ev] = _events(engine, "ACTION_ITEMS_EXTRACTED")
    assert ev["request_text_reasons"] == ["CLAUSE_SPAN", "CLAUSE_SPAN"]
    assert not body["extraction"]["corrections"]


def test_nonverbatim_clauses_stay_null_and_record_the_block_reason(api):
    app, _, engine, ids = api
    raw = "CHG-2507 Validation Report와 Stability 자료를 보여주세요."
    llm = FakeLLM(_v2(("VR", "Validation 관련 Report", ["VALIDATION"], "CHG-2507"),
                      ("STB", "Stability 자료", ["STABILITY"], "CHG-2507")))
    body = _register(app, llm, ids, raw).json()
    assert [i["request_text"] for i in body["action_items"]] == [None, None]
    [ev] = _events(engine, "ACTION_ITEMS_EXTRACTED")
    assert all(r in {"UNRESOLVED", "SHARED_SENTENCE"} for r in ev["request_text_reasons"])
    assert sum("request_text를 만들지 않음" in c for c in body["extraction"]["corrections"]) == 2


def test_too_long_original_is_not_truncated(api):
    app, _, engine, ids = api
    raw = "CHG-2507 변경 승인 기록 보여줘. " + "가" * 2100
    body = _register(app, FakeLLM(_v2(("승인 기록", "CHG-2507 변경 승인 기록", ["CHANGE_CONTROL"], "CHG-2507"))), ids, raw).json()
    assert body["action_items"][0]["request_text"] is None
    assert any("(TOO_LONG)" in c for c in body["extraction"]["corrections"])


def test_extraction_failure_is_unchanged(api):
    app, _, engine, ids = api
    body = _register(app, FakeLLM(error=ExtractionError("schema mismatch")), ids).json()
    assert body["extraction"]["status"] == "FAILED" and body["action_items"] == []
    with Session(engine) as s:  # 원문은 저장됨 (기존 계약)
        assert s.scalar(select(AuditRequest).where(AuditRequest.raw_text.like("CHG-2507 변경 승인%"))) is not None



def test_missing_implicit_scope_is_held_and_real_search_gate_prevents_execution(api):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.api.action_item_evidence import get_evidence_service
    from app.governance.acl import search_allowed_document_ids
    from app.search.service import SearchService
    from app.search.evidence_service import EvidenceService
    app, client, engine, ids = api
    parts=["CHG-8888 변경 기록 가져와.", "이 변경의 규격 비교 자료도 가져와.", "새 공급업체 평가 기록도 가져와."]
    llm=FakeLLM(_v2(("변경",parts[0],["CHANGE_CONTROL"],"CHG-8888"),
                    ("비교",parts[1],["CHANGE_CONTROL"],None),
                    ("평가",parts[2],["CHANGE_CONTROL"],None)))
    response=_register(app,llm,ids," ".join(parts))
    assert response.status_code==201
    body=response.json();held=body["action_items"][2]
    assert body["action_items"][1]["change_number"]=="CHG-8888"
    assert held["change_number"] is None and held["request_text"] is None
    [ev]=_events(engine,"ACTION_ITEMS_EXTRACTED")
    assert ev["request_text_reasons"][2]=="SCOPE_CONTEXT_AMBIGUOUS"
    confirmed=_confirm(client,held["id"],free=("product_code","lot_code","change_number"))
    assert confirmed.status_code==200
    answers=SimpleNamespace(search=SearchService(acl=search_allowed_document_ids,runtime=None),
                            answer=Mock(side_effect=AssertionError("search/answer must not execute")))
    app.dependency_overrides[get_evidence_service]=lambda: EvidenceService(answers)
    actor={"X-Actor-Id":confirmed.json()["assignee_id"],"X-Actor-Role":"ASSIGNEE"}
    result=client.post(f"{API_PREFIX}/action-items/{held['id']}/auto-search",json={"audit_session_id":str(ids["session"])},headers=actor)
    assert result.status_code==409 and result.json()["error"]["details"]["reason"]=="AUTO_SEARCH_BLOCKED"
    assert any(f["code"]=="REQUEST_TEXT_MISSING" for f in result.json()["error"]["details"]["findings"])
    answers.answer.assert_not_called()
    assert _events(engine,"SEARCH_EXECUTED")==[] and _events(engine,"EVIDENCE_ANSWER_GENERATED")==[]


def test_coverage_retry_exhaustion_exposes_failed_extraction_not_successful_merged_work(api):
    app, _, engine, ids=api
    raw="CHG-8888 승인 기록 보여줘. 영향 평가 문서 찾아줘. 언제 적용됐나요?"
    llm=FakeLLM(_v2(("승인",raw,["CHANGE_CONTROL"],"CHG-8888")))
    result=_register(app,llm,ids,raw)
    assert result.status_code==201 and result.json()["extraction"]["status"]=="FAILED"
    assert result.json()["action_items"]==[] and len(llm.schemas)==2
    [ev]=_events(engine,"ACTION_ITEMS_EXTRACTED")
    assert ev["status"]=="FAILED" and ev["action_item_ids"]==[]
    assert _events(engine,"SEARCH_EXECUTED")==[]
