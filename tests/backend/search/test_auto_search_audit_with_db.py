"""자동 검색(``EvidenceService``) Audit Trail — 실제 마이그레이션 DB에서 커밋 결과 확인 (contracts §5-K PROPOSED, §6.1).

``/auto-search``도 기록은 ``AnswerService`` 한 곳에서만 합니다. EA 1회 = ``SEARCH_EXECUTED`` 1건 + ``EVIDENCE_ANSWER_GENERATED``
1건이 같은 트랜잭션으로 커밋되고, 답변 기록이 실패하면 둘 다 롤백되며, DS는 검색 기록만, 게이트·ACL 거부는 기록 없음.
검색 ACL·Audit Trail·게이트는 실제, 코퍼스·라우터·로컬 답변 모델만 대역 (world fixture 재사용). Needs TEST_DATABASE_URL.
"""

import json
import re

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent
from app.governance.acl import search_allowed_document_ids
from app.governance.audit_trail import ActorContext
from app.search.answer_service import AnswerService
from app.search.evidence_service import AutoSearchBlocked, EvidenceService
from app.search.service import SearchForbidden, SearchService
from rag_service.answer import Completion, LocalAnswerGenerator
from rag_service.router import RouteDecision
from test_search_acl_with_db import world  # noqa: F401 — same DB fixture

REQUEST_TEXT = "밸리데이션 보고서를 보여주세요."
QUOTE = "밸리데이션 보고서 AUDIT_DISCLOSABLE 원문"
ACTOR = ActorContext("demo-user", "ASSIGNEE", "VALIDATION")


class Router:
    def __init__(self, route="EVIDENCE_ANSWER"):
        self.route_ = route

    def route(self, query):
        return RouteDecision(self.route_, "jev", None, 0.9, None, "jev-1.14.0", 1.0)


class Backend:
    """[TEST ONLY] local model stand-in: cites the AUDIT_DISCLOSABLE page."""
    runs_locally, model = True, "qwen3:8b"

    def complete(self, system, user, schema):
        blocks = dict(re.findall(r"\[(E\d+)\] (.*?)(?=\n\[E\d+\] |\Z)", user, re.S))
        eid = next(i for i, b in blocks.items() if "AUDIT_DISCLOSABLE" in b)
        raw = {"answer_status": "ANSWERED", "claims": [
            {"statement": "밸리데이션 보고서 원문이 있습니다.", "evidence_id": eid, "quote": QUOTE}]}
        return Completion(json.dumps(raw, ensure_ascii=False), "stop", None, self.model)


@pytest.fixture
def searchable(world):  # noqa: F811
    """world의 Action Item을 자동 검색 가능한 상태로 (증빙 유형 + request_text)."""
    engine, item_id = world[0], world[1]
    with Session(engine) as s, s.begin():
        it = s.get(ActionItem, item_id)
        it.evidence_type_codes, it.request_text = ["VALIDATION"], REQUEST_TEXT
    return world


def _events(engine):
    with Session(engine) as s:
        return [(e.event_type, e.payload) for e in s.scalars(select(AuditEvent).where(
            AuditEvent.event_type.in_(["SEARCH_EXECUTED", "EVIDENCE_ANSWER_GENERATED"])).order_by(AuditEvent.event_type))]


def _run(world, route="EVIDENCE_ANSWER", actor=ACTOR, **kw):
    engine, item_id, session_id, _, runtime = world
    answers = AnswerService(SearchService(acl=search_allowed_document_ids, runtime=runtime), Router(route),
                            LocalAnswerGenerator(Backend()), **kw)
    with Session(engine) as s, s.begin():  # one request = one transaction (TransactionalRoute)
        return EvidenceService(answers).run(s, actor, item_id, session_id)


def test_auto_search_commits_one_search_and_one_answer_event(searchable):
    result = _run(searchable)
    assert result.answer.answer.status == "ANSWERED" and result.request_text == REQUEST_TEXT
    events = _events(searchable[0])
    assert [t for t, _ in events] == ["EVIDENCE_ANSWER_GENERATED", "SEARCH_EXECUTED"]  # no duplicate
    (payload,) = [p for t, p in events if t == "EVIDENCE_ANSWER_GENERATED"]
    assert payload["action_item_id"] == str(searchable[1]) and payload["evidence_count"] == 1
    dumped = json.dumps(payload, ensure_ascii=False)
    assert REQUEST_TEXT not in dumped and QUOTE not in dumped and "원문이 있습니다" not in dumped


def test_answer_event_failure_rolls_back_the_search_record(searchable):
    def failing(*a, **k):
        raise RuntimeError("audit store down")
    with pytest.raises(RuntimeError):
        _run(searchable, recorder=failing)
    assert _events(searchable[0]) == []


def test_document_search_records_only_the_search(searchable):
    _run(searchable, route="DOCUMENT_SEARCH")
    assert [t for t, _ in _events(searchable[0])] == ["SEARCH_EXECUTED"]


def test_gate_block_and_acl_denial_record_nothing(world):  # noqa: F811 — request_text NULL → gate blocks
    with pytest.raises(AutoSearchBlocked):
        _run(world)
    with pytest.raises(SearchForbidden):
        _run(world, actor=ActorContext("admin-1", "ADMIN", None))
    assert _events(world[0]) == []
