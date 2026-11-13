"""근거 답변 Audit Trail — 실제 마이그레이션 DB에서 커밋 결과 확인 (contracts §6.1 EVIDENCE_ANSWER_GENERATED).

``SEARCH_EXECUTED``와 ``EVIDENCE_ANSWER_GENERATED``가 **같은 요청 트랜잭션**으로 함께 커밋되고, 답변 기록이 실패하면
둘 다 남지 않는지 확인합니다. 검색 ACL(app.governance.acl)·Audit Trail(record_event)은 실제, 코퍼스·라우터·로컬 답변
모델만 대역입니다 (test_search_acl_with_db.py의 world fixture 재사용). Needs TEST_DATABASE_URL.
"""

import json
import re

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditEvent
from app.governance.acl import search_allowed_document_ids
from app.governance.audit_trail import ActorContext
from app.search.answer_service import AnswerService
from app.search.service import SearchQuery, SearchService
from rag_service.answer import Completion, LocalAnswerGenerator
from rag_service.router import RouteDecision
from test_search_acl_with_db import world  # noqa: F401 — same DB fixture

QUERY = "밸리데이션 보고서"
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


def _events(engine):
    with Session(engine) as s:
        return sorted((e.event_type, e.payload) for e in s.scalars(select(AuditEvent).where(
            AuditEvent.event_type.in_(["SEARCH_EXECUTED", "EVIDENCE_ANSWER_GENERATED"]))))


def _run(world, route="EVIDENCE_ANSWER", **kw):
    engine, item_id, session_id, _, runtime = world
    service = AnswerService(SearchService(acl=search_allowed_document_ids, runtime=runtime), Router(route),
                            LocalAnswerGenerator(Backend()), **kw)
    with Session(engine) as s, s.begin():  # one request = one transaction (TransactionalRoute commits like this)
        return service.answer(s, ACTOR, SearchQuery(session_id, item_id, QUERY))


def test_search_and_answer_events_commit_together(world):
    result = _run(world)
    assert result.answer.status == "ANSWERED"
    types = [t for t, _ in _events(world[0])]
    assert types == ["EVIDENCE_ANSWER_GENERATED", "SEARCH_EXECUTED"]  # exactly one of each, committed
    (payload,) = [p for t, p in _events(world[0]) if t == "EVIDENCE_ANSWER_GENERATED"]
    assert payload["answer_status"] == "ANSWERED" and payload["evidence_count"] == 1
    assert payload["action_item_id"] == str(world[1]) and payload["answer_model"] == "qwen3:8b"
    dumped = json.dumps(payload, ensure_ascii=False)
    assert QUERY not in dumped and QUOTE not in dumped and "원문이 있습니다" not in dumped


def test_answer_event_failure_rolls_back_the_search_record_too(world):
    def failing(*a, **k):
        raise RuntimeError("audit store down")
    with pytest.raises(RuntimeError):
        _run(world, recorder=failing)
    assert _events(world[0]) == []  # same transaction: no SEARCH_EXECUTED without its answer record


def test_document_search_commits_only_the_search_record(world):
    _run(world, route="DOCUMENT_SEARCH")
    assert [t for t, _ in _events(world[0])] == ["SEARCH_EXECUTED"]
