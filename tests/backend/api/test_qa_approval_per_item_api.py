"""건별 QA 승인 기록 (2026-11-14, 유수환 결정 · 신예림 구현, 마이그레이션 9d4f7b2e6c18).

"QA 승인됨" = AUDIT_READY + 그 건에 QA가 직접 승인한 기록(action_items.qa_approved_by·at) + 제출 증빙 공개 승인 ACTIVE.
같은 문서라도 질문이 다르면 QA가 그 건을 직접 봐야 하므로, 다른 건의 QA 승인으로 문서가 공개 승인돼도 이 건은 QA 승인 전입니다.
기록은 감사 대기를 떠나면 상태 머신이 비우고, DB CHECK가 그 규칙을 지킵니다.
"""

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, ReleaseApproval

from test_qa_check_api import QA, _item, _place, _status, _to_audit_ready, api, u  # noqa: F401
from test_qa_check_shared_documents_api import _qa, _qa_approved, _sibling


def _record(engine, item):
    with Session(engine) as s:
        i = s.get(ActionItem, item)
        return i.qa_approved_by, i.qa_approved_at


def test_shared_document_approved_for_another_item_does_not_make_this_item_qa_approved(api):
    client, engine, _ = api
    a, auditor = _item(engine)
    b = _sibling(engine, a)
    _to_audit_ready(client, engine, a)
    _to_audit_ready(client, engine, b)  # 같은 PDF 하나만 제출 — 문서는 A와 같음
    assert _qa(client, a, "APPROVE").status_code == 200
    with Session(engine) as s:
        assert [x.status for x in s.scalars(select(ReleaseApproval))] == ["ACTIVE"]  # 문서는 A의 QA 승인으로 공개 승인됨

    # B: QA가 B를 보지 않았으므로 QA 승인 전 — 일정 배치 409, 목록 응답 qa_approved=false
    assert not _qa_approved(engine, b) and _record(engine, b) == (None, None)
    r = _place(client, b, auditor)
    assert (r.status_code, r.json()["error"]["details"]["reason"]) == (409, "QA_NOT_APPROVED")
    with Session(engine) as s:
        sid = s.get(ActionItem, b).audit_session_id
    rows = {x["id"]: x for x in client.get(u(f"/action-items?audit_session_id={sid}"), headers=QA).json()["items"]}
    assert (rows[str(a)]["qa_approved"], rows[str(b)]["qa_approved"]) == (True, False)

    # QA가 B를 직접 승인하면 그때 QA 승인됨 (문서 공개 승인은 새로 만들지 않음 — 이미 ACTIVE)
    r = _qa(client, b, "APPROVE")
    assert r.status_code == 200 and r.json()["qa_approved"] is True
    by, at = _record(engine, b)
    assert by == QA["X-Actor-Id"] and at is not None
    assert _place(client, b, auditor).status_code == 201


def test_qa_review_queue_reports_per_item_qa_approval_not_document_approval(api):
    """QA 검토 대기열(GET .../qa-review?include_ready=true)이 건별 qa_approved를 줌 (2026-11-16, 테스터1 시나리오 8-4).
    화면은 이 값으로 'QA 승인됨'·버튼 잠금을 정함 — 문서 공개 승인(release_status)만 보면 B까지 승인됨으로 보였음."""
    client, engine, _ = api
    a, _ = _item(engine)
    b = _sibling(engine, a)
    _to_audit_ready(client, engine, a)
    _to_audit_ready(client, engine, b)  # 같은 PDF
    with Session(engine) as s:
        sid = s.get(ActionItem, a).audit_session_id

    def queue():
        r = client.get(u(f"/audit-sessions/{sid}/qa-review?include_ready=true"), headers=QA)
        assert r.status_code == 200
        return {x["action_item_id"]: x for x in r.json()["items"]}

    rows = queue()
    assert (rows[str(a)]["qa_approved"], rows[str(b)]["qa_approved"]) == (False, False)
    assert _qa(client, a, "APPROVE").status_code == 200
    rows = queue()
    doc = rows[str(b)]["submitted"][0]["document_id"]
    assert rows[str(b)]["release_status"][doc] == "ACTIVE"  # 문서는 A 덕분에 공개 승인됨
    assert (rows[str(a)]["qa_approved"], rows[str(b)]["qa_approved"]) == (True, False)  # 그래도 B는 QA 승인 전
    assert _qa(client, b, "REJECT", "확인 필요").status_code == 200  # B는 여전히 QA가 결정할 수 있음
    assert queue()[str(a)]["qa_approved"] is True  # B의 Fail이 A를 풀지 않음 (#175)


def test_qa_fail_revokes_shared_document_when_other_item_has_no_qa_record(api):
    client, engine, _ = api
    a, _ = _item(engine)
    b = _sibling(engine, a)
    _to_audit_ready(client, engine, a)
    _to_audit_ready(client, engine, b)
    assert _qa(client, a, "APPROVE").status_code == 200  # B는 QA 승인 기록 없음
    assert _qa(client, a, "REJECT", "A 보완").status_code == 200
    with Session(engine) as s:
        assert [x.status for x in s.scalars(select(ReleaseApproval))] == ["REVOKED"]  # 지킬 QA 승인 건이 없음


def test_leaving_audit_ready_clears_the_record_and_logs_it(api):
    client, engine, _ = api
    a, _ = _item(engine)
    _to_audit_ready(client, engine, a)
    assert _qa(client, a, "APPROVE").status_code == 200
    assert _record(engine, a)[0] == QA["X-Actor-Id"]
    first_at = _record(engine, a)[1]
    assert _qa(client, a, "APPROVE").status_code == 200  # 다시 승인해도 처음 기록 그대로
    assert _record(engine, a)[1] == first_at

    assert _qa(client, a, "REJECT", "보완").status_code == 200
    assert _status(engine, a) == "COLLECTING" and _record(engine, a) == (None, None)
    with Session(engine) as s:
        ev = s.scalars(select(AuditEvent).where(
            AuditEvent.event_type == "ACTION_ITEM_STATUS_CHANGED", AuditEvent.entity_id == str(a),
        ).order_by(AuditEvent.id.desc())).first()  # fmt: skip
        assert (ev.payload["before"], ev.payload["after"], ev.payload["qa_approval_cleared"]) == ("AUDIT_READY", "COLLECTING", True)


@pytest.mark.parametrize(("status", "by", "at", "constraint"), [
    ("COLLECTING", "head-1", "now()", "qa_approval_only_audit_ready"),  # 감사 대기가 아니면 기록 불가
    ("AUDIT_READY", "head-1", None, "qa_approval_both_or_none"),  # 승인자·시각은 함께
    ("AUDIT_READY", None, "now()", "qa_approval_both_or_none"),
])  # fmt: skip
def test_db_check_keeps_record_consistent(api, status, by, at, constraint):
    _, engine, _ = api
    a, _ = _item(engine)
    with pytest.raises(IntegrityError, match=constraint), engine.begin() as conn:
        conn.execute(text(f"UPDATE action_items SET status = :st, qa_approved_by = :by, qa_approved_at = {at or 'NULL'} "
                          "WHERE id = :id"), {"st": status, "by": by, "id": a})  # fmt: skip


def test_migration_backfills_only_items_qa_approved_in_current_audit_ready(api, alembic_config):
    client, engine, _ = api
    approved, _ = _item(engine)
    _to_audit_ready(client, engine, approved)
    assert _qa(client, approved, "APPROVE").status_code == 200
    waiting = _sibling(engine, approved)
    _to_audit_ready(client, engine, waiting)  # 책임자 승인까지만, QA 결정 없음
    expected = _record(engine, approved)

    command.downgrade(alembic_config, "5e2b9d7c1a40")  # 칸이 사라짐 (Audit Trail 기록은 그대로)
    command.upgrade(alembic_config, "head")  # 기록에서 다시 채움
    by, at = _record(engine, approved)
    assert by == expected[0] and abs((at - expected[1]).total_seconds()) < 1  # 승인 기록 시각 ≈ 승인 시각
    assert _record(engine, waiting) == (None, None)
