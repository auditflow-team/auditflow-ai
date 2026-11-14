"""QA Fail과 여러 Action Item이 같이 쓰는 문서의 공개 승인 (2026-11-14, 신예림·유수환 확인).

공개 승인은 세션 안 DocRef 단위라, 같은 문서를 제출한 다른 건과 같이 쓰입니다.
- 다른 건이 QA 승인 상태면: Fail한 건의 QA Fail이 그 문서 승인을 무효화하지 않음 (다른 건의 QA 승인·일정이 모르게 풀리지 않게)
- 다른 건이 아직 QA 승인 전이면: 예전처럼 무효화 (그 건은 자기 QA 승인 때 다시 공개 승인됨)
Fail은 Fail한 건에만 남습니다: 상태 COLLECTING, QA 단계 OTHER 티켓, QA_REVIEW_DECIDED.payload.approvals_kept.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session
from support_people import test_assignment

from app.db.models import ActionItem, AuditEvent, AuditRequest, ErrorTicket, ReleaseApproval, ScheduleSlot
from app.governance import qa_check

from test_qa_check_api import QA, _item, _place, _status, _to_audit_ready, _upload, api, u  # noqa: F401


def _sibling(engine, first: uuid.UUID) -> uuid.UUID:
    """first와 같은 감사 세션·요청의 다른 Action Item (같은 담당자)."""
    with Session(engine) as s, s.begin():
        a = s.get(ActionItem, first)
        req = s.get(AuditRequest, a.audit_request_id)
        item = ActionItem(
            audit_session_id=a.audit_session_id, audit_request_id=req.id, title="VR 2", source="LLM", status="ASSIGNED",
            evidence_type_codes=["VALIDATION"], change_number="CHG-2507", display_no="Z-02",
            **{**test_assignment(s), "assignee_id": "val-1"},
        )  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _qa(client, item, decision, reason=None):
    body = {"decision": decision, **({"reason": reason} if reason else {})}
    return client.post(u(f"/action-items/{item}/qa-check"), json=body, headers=QA)


def _approvals(engine) -> list[str]:
    with Session(engine) as s:
        return [a.status for a in s.scalars(select(ReleaseApproval))]


def _qa_approved(engine, item) -> bool:
    with Session(engine) as s:
        return qa_check.is_qa_approved(s, s.get(ActionItem, item))


def _last_qa_event(engine, item) -> AuditEvent:
    with Session(engine) as s:
        return s.scalars(select(AuditEvent).where(
            AuditEvent.event_type == "QA_REVIEW_DECIDED", AuditEvent.entity_id == str(item),
            AuditEvent.payload["stage"].astext == "QA",
        ).order_by(AuditEvent.id.desc())).first()  # fmt: skip


def test_qa_fail_keeps_shared_approval_when_other_item_is_qa_approved(api):
    client, engine, _ = api
    a, auditor = _item(engine)
    b = _sibling(engine, a)
    _to_audit_ready(client, engine, a)
    _to_audit_ready(client, engine, b)  # 같은 PDF를 올림 → 같은 문서(DocRef)를 두 건이 제출
    assert _qa(client, a, "APPROVE").status_code == 200
    assert _qa(client, b, "APPROVE").status_code == 200
    assert _place(client, b, auditor).status_code == 201  # B는 일정까지 확정

    r = _qa(client, a, "REJECT", "A 보완 필요")
    assert r.status_code == 200, r.text

    # B: QA 승인·일정 그대로, 공개 승인도 그대로
    assert _status(engine, b) == "AUDIT_READY" and _qa_approved(engine, b)
    assert _approvals(engine) == ["ACTIVE"]
    with Session(engine) as s:
        assert [x.status for x in s.scalars(select(ScheduleSlot).where(ScheduleSlot.action_item_id == b))] == ["CONFIRMED"]
    # A: Fail은 A에만 — 보완(COLLECTING) + QA 단계 티켓 + 남긴 승인 기록
    assert _status(engine, a) == "COLLECTING"
    with Session(engine) as s:
        [t] = s.scalars(select(ErrorTicket).where(ErrorTicket.action_item_id == a, ErrorTicket.created_stage == "QA"))
        assert t.ticket_reason == "A 보완 필요"
        assert s.scalars(select(ErrorTicket).where(ErrorTicket.action_item_id == b)).all() == []
    ev = _last_qa_event(engine, a)
    assert ev.payload["decision"] == "REJECTED"
    [kept] = ev.payload["approvals_kept"]
    assert kept["qa_approved_items"] == [str(b)]


def test_qa_fail_revokes_shared_approval_when_other_item_is_not_yet_qa_approved(api):
    client, engine, _ = api
    a, _ = _item(engine)
    b = _sibling(engine, a)
    _to_audit_ready(client, engine, a)
    assert _upload(client, b, body=b"%PDF-1.4\n% only for B\n", name="B 추가 자료.pdf").status_code == 201
    _to_audit_ready(client, engine, b)  # B = 공유 문서 + B만의 문서, 책임자 승인까지 (QA 검토 전)
    assert _qa(client, a, "APPROVE").status_code == 200
    assert not _qa_approved(engine, b)  # B만의 문서는 아직 공개 승인 없음 → B는 QA 승인 전

    assert _qa(client, a, "REJECT", "A 보완").status_code == 200
    assert _approvals(engine) == ["REVOKED"]  # 지킬 QA 승인 건이 없으면 예전처럼 무효화
    assert _last_qa_event(engine, a).payload["approvals_kept"] == []

    # B는 자기 QA 승인 때 두 문서 모두 공개 승인을 새로 받음
    assert _qa(client, b, "APPROVE").status_code == 200
    assert _qa_approved(engine, b) and sorted(_approvals(engine)) == ["ACTIVE", "ACTIVE", "REVOKED"]


def test_qa_fail_without_shared_documents_still_revokes(api):
    client, engine, _ = api
    a, _ = _item(engine)
    _to_audit_ready(client, engine, a)
    assert _qa(client, a, "APPROVE").status_code == 200
    assert _qa(client, a, "REJECT", "보완").status_code == 200
    assert _approvals(engine) == ["REVOKED"] and _status(engine, a) == "COLLECTING"
