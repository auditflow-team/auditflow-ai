"""(PROPOSED, backup/gpt-document-focus) /auto-search document_focus — 실제 마이그레이션 DB + HTTP.

확인: EVIDENCE_ANSWER에서만 Top5 문서마다 결과가 hits와 같은 순서·DocRef로 붙음, DOCUMENT_SEARCH·기능 꺼짐이면 빈 목록,
Top5 순위 불변, 기록 payload에 요약 원문 없음(해시만), 기능이 꺼져 있으면 기존 payload 그대로(새 키 없음).
대역: 라우터, 문서별 요약 백엔드(정해 둔 JSON), 메모리 코퍼스(world fixture). Needs TEST_DATABASE_URL.
"""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.search import get_answer_service
from app.db.models import ActionItem, AuditEvent
from app.governance.acl import search_allowed_document_ids
from app.main import API_PREFIX, create_app
from app.search.answer_service import AnswerService
from app.search.service import SearchService
from rag_service.answer import Completion
from rag_service.document_focus import DocumentFocusService
from rag_service.router import RouteDecision
from test_search_acl_with_db import TEXT, world  # noqa: F401 — 같은 DB·메모리 코퍼스 fixture

STAFF = {"X-Actor-Id": "demo-user", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION"}
REQUEST_TEXT = "밸리데이션 보고서를 보여주세요."
EA = RouteDecision("EVIDENCE_ANSWER", "jev", None, 0.9, None, "jev-1.14.0", 10.0, 100)
DS = RouteDecision("DOCUMENT_SEARCH", "jev", None, 0.9, None, "jev-1.14.0", 10.0, 100)


class Router:
    def __init__(self, decision):
        self.decision = decision

    def route(self, query):
        return self.decision


class Backend:
    """[TEST ONLY] 문서별 요약 백엔드 대역 (v3): 요구사항 1개, 근거 L1, 그 줄 내용으로 요약 문장 1개."""
    runs_locally, model = True, "fake-focus"

    def __init__(self):
        self.calls = []

    def complete(self, system, user, schema):
        self.calls.append(user)
        cls = next(c for c in ("AUDIT_DISCLOSABLE", "RESTRICTED", "INTERNAL_ONLY") if f"문서: 보고서 {c}" in user)
        assert f"L1 | {TEXT[cls].strip()}" in user  # 본문 전체가 줄 번호와 함께 감
        raw = {"requirements": [{"id": "R1", "text": "밸리데이션 보고서", "status": "FOUND", "evidence_lines": [1]}],
               "summary_sentences": [{"text": f"{TEXT[cls].strip()}이 기록되어 있습니다.", "requirement_ids": ["R1"],
                                      "evidence_lines": [1]}], "answer_scope": "FULL"}
        return Completion(json.dumps(raw, ensure_ascii=False), "stop", None, self.model, 900, 60)


@pytest.fixture
def make(world, api_people):  # noqa: F811
    engine, item_id, session_id, _, runtime = world
    with Session(engine) as s, s.begin():
        it = s.get(ActionItem, item_id)
        it.evidence_type_codes, it.request_text = ["VALIDATION"], REQUEST_TEXT

    def build(decision, focus_backend):
        app = create_app()
        focus = DocumentFocusService(focus_backend) if focus_backend else None
        app.dependency_overrides[get_answer_service] = lambda: AnswerService(
            SearchService(acl=search_allowed_document_ids, runtime=runtime), Router(decision), None, True, focus=focus)
        return TestClient(app, raise_server_exceptions=False)

    return build, engine, item_id, session_id


def _post(client, item_id, session_id):
    r = client.post(f"{API_PREFIX}/action-items/{item_id}/auto-search", headers=STAFF, json={"audit_session_id": str(session_id)})
    assert r.status_code == 200, r.text
    return r.json()


def _answer_event(engine):
    with Session(engine) as s:
        rows = list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == "EVIDENCE_ANSWER_GENERATED")))
    return rows[-1].payload if rows else None


def test_evidence_answer_gets_one_focus_per_hit_in_the_same_order(make):
    build, engine, item_id, session_id = make
    be = Backend()
    out = _post(build(EA, be), item_id, session_id)
    hits, focus = out["hits"], out["document_focus"]
    assert [f["document"] for f in focus] == [h["document"] for h in hits] and len(focus) == len(hits) == 3
    assert len(be.calls) == 3  # 문서당 1회
    assert all(f["status"] == "ANSWERED" and f["page"] == 1 and f["summary"] for f in focus)
    # 사용자 출력은 소제목 출처 + 요약뿐 — 근거 원문(인용)은 응답에 없음. 근거가 머리말 줄이라 출처는 null(문서 머리말)
    assert all(set(f) == {"document", "status", "reason", "section_path", "page", "summary", "answer_scope", "sources"} for f in focus)
    assert all(f["section_path"] is None and f["sources"] == [{"section_path": None, "page": 1}] for f in focus)
    # 각 요약은 자기 문서 근거만 씀 (다른 문서와 섞이지 않음)
    titles = {h["document"]["document_id"]: h["title"] for h in hits}
    for f in focus:
        assert titles[f["document"]["document_id"]].split()[-1] in f["summary"]


def test_audit_payload_has_focus_status_but_never_the_summary_text(make):
    build, engine, item_id, session_id = make
    out = _post(build(EA, Backend()), item_id, session_id)
    payload = _answer_event(engine)
    assert [d["status"] for d in payload["document_focus"]] == ["ANSWERED"] * 3
    assert (payload["focus_model"], payload["focus_backend"], payload["focus_prompt_version"]) == ("fake-focus", "", "document-focus-v3")
    assert payload["document_focus"][0]["sources"] == [{"section_path": None, "page": 1}]  # 출처 위치만, 원문 없음
    dumped = json.dumps(payload, ensure_ascii=False)
    for f in out["document_focus"]:
        assert f["summary"] not in dumped  # 해시만
    assert "원문" not in dumped  # 근거 줄 원문도 기록 payload에 없음


def test_document_search_and_feature_off_return_no_focus_and_keep_the_old_payload(make):
    build, engine, item_id, session_id = make
    be = Backend()
    ds = _post(build(DS, be), item_id, session_id)
    assert ds["document_focus"] == [] and be.calls == []
    off = _post(build(EA, None), item_id, session_id)
    assert off["document_focus"] == []
    assert "document_focus" not in _answer_event(engine)  # 기능이 꺼져 있으면 기존 payload 키 그대로


def test_top5_is_identical_with_and_without_focus(make):
    build, engine, item_id, session_id = make
    with_focus = _post(build(EA, Backend()), item_id, session_id)["hits"]
    without = _post(build(EA, None), item_id, session_id)["hits"]
    assert [(h["document"], h["rank"]) for h in with_focus] == [(h["document"], h["rank"]) for h in without]
