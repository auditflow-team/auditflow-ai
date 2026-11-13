"""POST /api/v1/action-items/{id}/auto-search (PROPOSED §5-K) — DB·네트워크·API 키 없음.

검색 부분은 실제 SearchService, 라우터는 가짜, 답변기는 실제 LocalAnswerGenerator(로컬 백엔드 Fake) — main(PR #154)
test_search_answer_api.py와 같은 test double을 씁니다. EVIDENCE_ANSWER_GENERATED는 AnswerService가 기록하므로
(contracts §6.1) 이벤트는 AnswerService의 기록 함수로 받습니다(EvidenceService는 기록하지 않음 — 중복 방지). 확인: 검색어는 저장된 request_text, /search와 같은 Top5, 순서
(ACL → 상태 → 게이트 → 외부 호출), 게이트 차단 시 아무것도 보내지 않음, 인용(문서 ID·페이지·section_path),
EVIDENCE_ANSWER_GENERATED 기록 형식, NO_EVIDENCE, 기존 governance POST .../evidence와 경로 충돌 없음.
"""

from types import SimpleNamespace
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api import action_item_evidence as auto_api
from app.api import errors
from app.api import search as search_api
from app.api.deps import get_actor, get_db
from app.governance.acl import AclDenied
from app.search.answer_service import AnswerService
from app.search.evidence_service import EvidenceService

from test_search_answer_api import (A, FACT, HEADERS, SESSION, FakeRouter, header_actor, local_generator,  # noqa: F401
                                    search_service)

REQ = "CHG-2507 변경 승인일과 적용 가능일을 알려주세요."


def item(status="ASSIGNED", change="CHG-2507", request_text=REQ, codes=("CHANGE_CONTROL",), lot=None, product=None):
    return SimpleNamespace(id=uuid.uuid4(), audit_session_id=SESSION, status=status, product_code=product, lot_code=lot,
                           change_number=change, request_text=request_text, evidence_type_codes=list(codes))


def client(evidence: EvidenceService | None = None, search=None):
    app = FastAPI()
    errors.install(app)
    app.include_router(search_api.router, prefix="/api/v1")
    app.include_router(auto_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: object()
    app.dependency_overrides[get_actor] = header_actor
    if evidence is not None:
        app.dependency_overrides[auto_api.get_evidence_service] = lambda: evidence
    if search is not None:
        app.dependency_overrides[search_api.get_search_service] = lambda: search
    return TestClient(app)


def post(c, it, **body):
    return c.post(f"/api/v1/action-items/{it.id}/auto-search", json={"audit_session_id": str(it.audit_session_id)} | body,
                  headers=HEADERS)


def service(it, route="EVIDENCE_ANSWER", acl=None, enabled=True, calls=None, searched=None):
    events, router = [], FakeRouter(route)
    svc = search_service(it, **({"acl": acl} if acl else {}), recorded=searched if searched is not None else [])
    ev = EvidenceService(AnswerService(svc, router, local_generator(calls=calls), enabled,
                                       recorder=lambda s, actor, q, payload: events.append(payload)))
    return ev, router, events


# --- 정상 경로 ---------------------------------------------------------------


def test_document_search_uses_stored_request_text_and_same_top5_as_search():
    it, searched = item(request_text="CHG-2507 변경 승인 기록 보여줘"), []
    ev, router, events = service(it, route="DOCUMENT_SEARCH", searched=searched)
    plain = client(search=search_service(it)).post("/api/v1/search", headers=HEADERS, json={
        "audit_session_id": str(SESSION), "action_item_id": str(it.id), "query_text": it.request_text}).json()
    r = post(client(ev), it)
    assert r.status_code == 200
    d = r.json()
    assert (d["query_source"], d["request_text"], d["route"], d["answer_status"]) == (
        "REQUEST_TEXT", it.request_text, "DOCUMENT_SEARCH", "NOT_REQUESTED")
    assert [{k: v for k, v in h.items() if k != "section_path"} for h in d["hits"]] == plain["hits"]
    assert all("section_path" in h for h in d["hits"]) and d["hits"][0]["section_path"] is not None
    assert searched[0][0] == it.request_text and router.calls == [it.request_text]  # 검색어 = 저장된 request_text
    assert events == []  # DOCUMENT_SEARCH 경로는 EVIDENCE_ANSWER_GENERATED를 남기지 않음 (contracts §6.1)
    assert d["scope"] == {"product_code": None, "lot_code": None, "change_number": "CHG-2507"}


def test_evidence_answer_cites_document_page_section_and_records_event_without_text():
    it, calls = item(), []
    ev, _, events = service(it, calls=calls)
    d = post(client(ev), it).json()
    assert (d["route"], d["answer_status"]) == ("EVIDENCE_ANSWER", "ANSWERED")
    (c,) = d["citations"]
    assert c["document"]["document_id"] == str(A.ref.document_id) and c["page"] == 2 and c["section_path"] == "2. 일정"
    assert c["quote"] == FACT and c["document"] in [h["document"] for h in d["hits"]]
    (p,) = events
    assert set(p) == {"action_item_id", "route", "route_source", "router_model", "router_prompt_version", "answer_status",
                      "answer_reason", "answer_model", "answer_prompt_version", "search_config_id", "evidence_count",
                      "citations", "answer_sha256"}  # contracts §6.1 EVIDENCE_ANSWER_GENERATED
    assert (p["route"], p["answer_status"], p["evidence_count"]) == ("EVIDENCE_ANSWER", "ANSWERED", 1)
    assert p["citations"] == [{"document": A.ref, "page": 2}] and len(p["answer_sha256"]) == 64
    blob = repr(p)
    assert REQ not in blob and FACT not in blob and d["grounded_answer"] not in blob  # 질문·인용 구절·답변 문장 없음


def test_no_allowed_documents_gives_no_evidence_and_records_it():
    it, calls = item(), []
    ev, _, events = service(it, acl=lambda s, a, i: set(), calls=calls)
    d = post(client(ev), it).json()
    assert (d["hits"], d["answer_status"], d["citations"]) == ([], "NO_EVIDENCE", [])
    assert calls == [] and [e["answer_status"] for e in events] == ["NO_EVIDENCE"]


def test_disabled_answer_feature_returns_top5_only():
    it = item()
    ev, router, events = service(it, enabled=False)
    d = post(client(ev), it).json()
    assert (d["route"], d["route_source"], d["answer_status"]) == ("DOCUMENT_SEARCH", "disabled", "NOT_REQUESTED")
    assert router.calls == [] and events == [] and d["hits"]


# --- 순서·거부: 외부 호출 전에 멈춤 --------------------------------------------------


def test_acl_denied_is_403_before_gate_even_without_request_text():
    """거부된 요청 주체는 Action Item 상태·request_text 여부를 알 수 없음 (403이 먼저)."""
    it, calls = item(request_text=None), []
    ev, router, _ = service(it, acl=lambda s, a, i: (_ for _ in ()).throw(AclDenied("unknown")), calls=calls)
    r = post(client(ev), it)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCESS_DENIED") and router.calls == [] and calls == []


@pytest.mark.parametrize("make, status", [
    (lambda it: {"path_id": uuid.uuid4()}, 404),
    (lambda it: {"session": uuid.uuid4()}, 422),
])
def test_missing_item_and_other_session(make, status):
    it = item()
    ev, router, _ = service(it)
    kw = make(it)
    target = SimpleNamespace(id=kw.get("path_id", it.id), audit_session_id=kw.get("session", it.audit_session_id))
    r = post(client(ev), target)
    assert r.status_code == status and router.calls == []


def test_non_searchable_state_is_409_state_not_gate():
    it = item(status="DRAFT", request_text=None)
    ev, router, _ = service(it)
    r = post(client(ev), it)
    assert r.status_code == 409 and "reason" not in r.json()["error"].get("details", {}) and router.calls == []


@pytest.mark.parametrize("kw, code", [
    ({"request_text": None}, "REQUEST_TEXT_MISSING"),  # 기존 행(NULL)은 자동 검색 안 함
    ({"codes": ()}, "EVIDENCE_TYPE_REQUIRED"),
    ({"change": None, "product": "CHG-2507"}, "SCOPE_FIELD_FORMAT"),
    ({"change": "CHG-2601"}, "REQUEST_TEXT_SCOPE_MISMATCH"),  # 범위를 고쳤는데 request_text는 그대로
    ({"change": None, "codes": ("MBR",), "request_text": "P-001의 Lot B-2401과 B-2402 제조기록서를 제출해 주세요."},
     "REQUEST_TEXT_MULTI_VALUE"),  # 복수 Lot
    ({"lot": "B-2401, B-2402", "change": None, "codes": ("MBR",), "request_text": "Lot B-2401과 B-2402 제조기록서"},
     "SCOPE_MULTI_VALUE"),
    ({"change": None}, "REQUEST_TEXT_SCOPE_UNLINKED"),  # request_text에 CHG-2507이 있는데 범위 칸이 비어 있음(=제한 없음)
])
def test_gate_blocks_before_search_and_external_calls(kw, code):
    it, calls, searched = item(**kw), [], []
    ev, router, events = service(it, calls=calls, searched=searched)
    r = post(client(ev), it)
    err = r.json()["error"]
    assert (r.status_code, err["code"], err["details"]["reason"]) == (409, "INVALID_STATE_TRANSITION", "AUTO_SEARCH_BLOCKED")
    assert code in [f["code"] for f in err["details"]["findings"]]
    assert searched == [] and router.calls == [] and calls == [] and events == []  # 검색·기록·외부 호출 없음


def test_client_cannot_send_a_query():
    it = item()
    ev, router, _ = service(it)
    assert post(client(ev), it, query_text="다른 질문").status_code == 422 and router.calls == []


# --- 경로 충돌 없음 -----------------------------------------------------------


def test_route_does_not_shadow_governance_evidence_selection():
    from app.main import create_app

    paths = create_app().openapi()["paths"]
    assert "post" in paths["/api/v1/action-items/{action_item_id}/auto-search"]
    gov = paths["/api/v1/action-items/{action_item_id}/evidence"]["post"]
    assert gov["operationId"].startswith("select_evidence") or "governance" in "".join(gov.get("tags", []))


# --- Audit Trail: 자동 검색도 EVIDENCE_ANSWER_GENERATED는 정확히 1건 (AnswerService 한 곳에서만) ---------------


def test_auto_search_writes_exactly_one_answer_event_through_the_real_recorder():
    """실제 record_event(기본 기록 함수)로 확인: EvidenceService가 따로 기록하지 않아 EA 1회 = 이벤트 1건."""
    from app.db.models import AuditEvent

    it, added, other = item(), [], []

    class Session:  # record_event의 add·flush만 허용
        def add(self, obj):
            added.append(obj)

        def flush(self):
            pass

        def __getattr__(self, name):
            other.append(name)
            raise AssertionError(f"unexpected DB session use: {name}")
    ev = EvidenceService(AnswerService(search_service(it), FakeRouter(), local_generator()))
    c = client(ev)
    c.app.dependency_overrides[get_db] = lambda: Session()
    r = post(c, it)
    assert r.status_code == 200 and r.json()["answer_status"] == "ANSWERED"
    assert other == [] and [e.event_type for e in added] == ["EVIDENCE_ANSWER_GENERATED"]
    assert isinstance(added[0], AuditEvent) and added[0].entity_id == str(it.id)


def test_evidence_service_has_no_recorder_of_its_own():
    import inspect

    from app.search import evidence_service as ES
    assert "recorder" not in inspect.signature(EvidenceService.__init__).parameters
    assert not hasattr(ES, "record_answer_event") and not hasattr(ES, "answer_event_payload")
