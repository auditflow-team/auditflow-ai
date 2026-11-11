"""Release Gate · QA 공개 승인 DB 통합 테스트."""

import hashlib
import uuid

import pytest
from sqlalchemy.orm import Session

from app.db.models import AuditSession, Document, ReleaseApproval
from app.governance.audit_trail import ActorContext, EventType, list_events
from app.governance.release_gate import (
    DocRef,
    HashMismatch,
    InvalidStateTransition,
    NotFound,
    ReasonCode,
    ReleaseError,
    VersionMismatch,
    approve_release,
    evaluate_release_gate,
    revoke_release_approval,
)

QA = ActorContext("qa-1", "QA", "QA")  # 공개 승인·무효화는 QA 역할만 (contracts §5-G)
EXPORTER = ActorContext("front-1", "FRONT_ROOM", None)
FILE_BYTES = b"synthetic validation report"
FILE_SHA = hashlib.sha256(FILE_BYTES).hexdigest()


def _new_session(engine) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        return sess.id


def _new_document(engine, *, disclosure="AUDIT_DISCLOSABLE", sha=FILE_SHA, version="v1.0") -> DocRef:
    doc_id = uuid.uuid4()
    with Session(engine) as s, s.begin():
        s.add(
            Document(
                id=doc_id,
                doc_key=f"DOC-{doc_id.hex[:6]}",
                document_number=f"VR-{doc_id.hex[:6]}",
                version=version,
                sha256=sha,
                file_name=f"DOC-{doc_id.hex[:6]}.pdf",
                title="테스트 문서",
                document_type="Validation",
                approval_status="APPROVED",
                owner_department="QA",
                disclosure_class=disclosure,
                raw_metadata={},
            )
        )
    return DocRef(doc_id, version, sha)


def _approve(engine, session_id, ref) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        return approve_release(s, audit_session_id=session_id, document=ref, actor=QA).id


def _gate(engine, session_id, refs, **kwargs):
    with Session(engine) as s, s.begin():
        return evaluate_release_gate(
            s, audit_session_id=session_id, candidates=refs, actor=EXPORTER, **kwargs
        )


def _reasons(result) -> dict:
    return {e.document: e.reason_code for e in result.excluded}


# ---------- 판정 ----------


def test_only_approved_docref_is_allowed(migrated_db):
    sid = _new_session(migrated_db)
    approved = _new_document(migrated_db)
    not_approved = _new_document(migrated_db)
    _approve(migrated_db, sid, approved)

    result = _gate(migrated_db, sid, [approved, not_approved])
    assert result.allowed == (approved,)
    assert _reasons(result) == {not_approved: ReasonCode.NOT_APPROVED}


def test_each_mismatch_has_its_own_reason(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    _approve(migrated_db, sid, ref)
    wrong_version = DocRef(ref.document_id, "v0.9", ref.sha256)
    wrong_hash = DocRef(ref.document_id, ref.version, "0" * 64)
    unknown = DocRef(uuid.uuid4(), "v1.0", FILE_SHA)

    result = _gate(migrated_db, sid, [wrong_version, wrong_hash, unknown])
    assert result.allowed == ()
    assert _reasons(result) == {
        wrong_version: ReasonCode.VERSION_MISMATCH,
        wrong_hash: ReasonCode.HASH_MISMATCH,
        unknown: ReasonCode.NOT_APPROVED,
    }


def test_acl_is_checked_even_if_approved(migrated_db):
    sid = _new_session(migrated_db)
    restricted = _new_document(migrated_db, disclosure="RESTRICTED")
    internal = _new_document(migrated_db, disclosure="INTERNAL_ONLY")
    _approve(migrated_db, sid, restricted)
    _approve(migrated_db, sid, internal)

    result = _gate(migrated_db, sid, [restricted, internal])
    assert result.allowed == ()
    assert set(_reasons(result).values()) == {ReasonCode.ACL_DENIED}


def test_custom_acl_is_used(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    _approve(migrated_db, sid, ref)
    result = _gate(migrated_db, sid, [ref], acl=lambda actor, doc: False)
    assert _reasons(result) == {ref: ReasonCode.ACL_DENIED}


def test_approval_in_other_session_does_not_count(migrated_db):
    approved_in = _new_session(migrated_db)
    other = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    _approve(migrated_db, approved_in, ref)
    assert _reasons(_gate(migrated_db, other, [ref])) == {ref: ReasonCode.NOT_APPROVED}


def test_revoked_approval_is_excluded_from_next_evaluation(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    approval_id = _approve(migrated_db, sid, ref)
    assert _gate(migrated_db, sid, [ref]).allowed == (ref,)

    with Session(migrated_db) as s, s.begin():
        revoke_release_approval(s, approval_id, actor=QA, reason="잘못된 첨부")

    # 이전 판정(allowed)을 재사용하지 않고 다시 판정 → 빠짐 (contracts §7-6)
    assert _reasons(_gate(migrated_db, sid, [ref])) == {ref: ReasonCode.APPROVAL_REVOKED}


def test_reapproval_after_revoke_allows_again(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    first = _approve(migrated_db, sid, ref)
    with Session(migrated_db) as s, s.begin():
        revoke_release_approval(s, first, actor=QA, reason="재검토")
    _approve(migrated_db, sid, ref)
    assert _gate(migrated_db, sid, [ref]).allowed == (ref,)


def test_approval_of_old_file_does_not_cover_new_file(migrated_db):
    sid = _new_session(migrated_db)
    old = _new_document(migrated_db)
    _approve(migrated_db, sid, old)
    new_sha = "b" * 64
    with Session(migrated_db) as s, s.begin():  # 파일이 바뀌어 다시 시드됨
        s.get(Document, old.document_id).sha256 = new_sha
    new = DocRef(old.document_id, old.version, new_sha)

    result = _gate(migrated_db, sid, [old, new])
    assert result.allowed == ()
    assert _reasons(result) == {old: ReasonCode.HASH_MISMATCH, new: ReasonCode.NOT_APPROVED}


def test_file_bytes_are_checked_when_files_dir_given(migrated_db, tmp_path):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    _approve(migrated_db, sid, ref)
    with Session(migrated_db) as s:
        path = tmp_path / s.get(Document, ref.document_id).file_name

    assert _reasons(_gate(migrated_db, sid, [ref], files_dir=tmp_path)) == {
        ref: ReasonCode.HASH_MISMATCH  # 파일 없음 → 확인 불가 → 제외
    }
    path.write_bytes(FILE_BYTES)
    assert _gate(migrated_db, sid, [ref], files_dir=tmp_path).allowed == (ref,)
    path.write_bytes(FILE_BYTES + b" tampered")
    assert _reasons(_gate(migrated_db, sid, [ref], files_dir=tmp_path)) == {
        ref: ReasonCode.HASH_MISMATCH
    }


def test_duplicate_candidates_are_judged_once(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    _approve(migrated_db, sid, ref)
    assert _gate(migrated_db, sid, [ref, ref]).allowed == (ref,)


def test_unknown_session_is_an_error(migrated_db):
    ref = _new_document(migrated_db)
    with pytest.raises(NotFound):
        _gate(migrated_db, uuid.uuid4(), [ref])


# ---------- Audit Trail 기록 ----------


def test_gate_evaluation_is_recorded_with_reasons(migrated_db):
    sid = _new_session(migrated_db)
    ok = _new_document(migrated_db)
    ng = _new_document(migrated_db)
    _approve(migrated_db, sid, ok)
    _gate(migrated_db, sid, [ok, ng])

    with Session(migrated_db) as s:
        [event] = list_events(s, audit_session_id=sid, event_types=[EventType.RELEASE_GATE_EVALUATED])
    assert event.actor_id == EXPORTER.actor_id
    assert event.payload["allowed"] == [
        {"document_id": str(ok.document_id), "version": ok.version, "sha256": ok.sha256}
    ]
    assert event.payload["excluded"] == [
        {
            "document": {"document_id": str(ng.document_id), "version": ng.version, "sha256": ng.sha256},
            "reason_code": "NOT_APPROVED",
        }
    ]
    assert event.payload["file_hash_checked"] is False


def test_approve_and_revoke_are_recorded(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    approval_id = _approve(migrated_db, sid, ref)
    with Session(migrated_db) as s, s.begin():
        revoke_release_approval(s, approval_id, actor=QA, reason="오첨부")
    with Session(migrated_db) as s:
        events = list_events(s, entity_type="release_approval", entity_id=approval_id)
        approval = s.get(ReleaseApproval, approval_id)
    assert [e.event_type for e in events] == ["RELEASE_APPROVED", "RELEASE_APPROVAL_REVOKED"]
    assert events[1].payload["reason"] == "오첨부"
    assert (approval.status, approval.revoked_by, approval.revoke_reason) == ("REVOKED", "qa-1", "오첨부")
    assert approval.revoked_at is not None


# ---------- 승인 요청 검증 ----------


def test_approve_rejects_hash_or_version_not_matching_registry(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    no_file = _new_document(migrated_db, sha=None)
    with Session(migrated_db) as s:
        with pytest.raises(HashMismatch):
            approve_release(s, audit_session_id=sid, document=DocRef(ref.document_id, ref.version, "0" * 64), actor=QA)
        with pytest.raises(VersionMismatch):
            approve_release(s, audit_session_id=sid, document=DocRef(ref.document_id, "v9", ref.sha256), actor=QA)
        with pytest.raises(HashMismatch):  # 등록 해시가 없는 문서는 승인할 수 없음
            approve_release(s, audit_session_id=sid, document=DocRef(no_file.document_id, "v1.0", FILE_SHA), actor=QA)
        with pytest.raises(NotFound):
            approve_release(s, audit_session_id=sid, document=DocRef(uuid.uuid4(), "v1.0", FILE_SHA), actor=QA)


def test_double_approve_and_double_revoke_are_rejected(migrated_db):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    approval_id = _approve(migrated_db, sid, ref)
    with pytest.raises(InvalidStateTransition):
        _approve(migrated_db, sid, ref)
    with Session(migrated_db) as s:
        with pytest.raises(ReleaseError, match="사유"):
            revoke_release_approval(s, approval_id, actor=QA, reason="  ")
    with Session(migrated_db) as s, s.begin():
        revoke_release_approval(s, approval_id, actor=QA, reason="r")
    with Session(migrated_db) as s:
        with pytest.raises(InvalidStateTransition):
            revoke_release_approval(s, approval_id, actor=QA, reason="r")


# ---------- [조건 A, 2026-11-11 세 명 합의] 열린 BLOCKING 티켓이 있는 문서는 공개 승인 거부 ----------


def _item_in(engine, session_id) -> uuid.UUID:
    from support_people import test_assignment, test_auditor

    from app.db.models import ActionItem, AuditRequest

    with Session(engine) as s, s.begin():
        req = AuditRequest(audit_session_id=session_id, auditor_id=test_auditor(s, session_id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=session_id, audit_request_id=req.id, title="VR", source="LLM",
                          status="ASSIGNED", **test_assignment(s))  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _ticket(engine, item_id, document_id, *, status="OPEN", severity="BLOCKING", error_code="WRONG_VERSION"):
    from app.db.models import ErrorTicket

    with Session(engine) as s, s.begin():
        t = ErrorTicket(action_item_id=item_id, document_id=document_id, error_code=error_code, severity=severity,
                        rule_id="VER-01", rule_set_version="v", message="m", status=status)  # fmt: skip
        s.add(t)
        s.flush()
        return t.id


@pytest.mark.parametrize("status", ["OPEN", "ASSIGNED", "FIX_IN_PROGRESS", "RECHECK"])
def test_open_blocking_ticket_rejects_approval(migrated_db, status):
    from app.governance.release_gate import OpenBlockingTickets

    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    tid = _ticket(migrated_db, _item_in(migrated_db, sid), ref.document_id, status=status)
    with Session(migrated_db) as s:
        with pytest.raises(OpenBlockingTickets) as exc:
            approve_release(s, audit_session_id=sid, document=ref, actor=QA)
        assert exc.value.ticket_ids == [tid]
        assert isinstance(exc.value, InvalidStateTransition)  # 기존 409 매핑과 같은 계열
    with Session(migrated_db) as s:
        assert s.query(ReleaseApproval).filter_by(audit_session_id=sid).count() == 0
        assert not [e for e in list_events(s, audit_session_id=sid) if e.event_type == EventType.RELEASE_APPROVED]


@pytest.mark.parametrize("status", ["RESOLVED", "REJECTED"])
def test_closed_ticket_does_not_block_approval(migrated_db, status):
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    _ticket(migrated_db, _item_in(migrated_db, sid), ref.document_id, status=status)
    _approve(migrated_db, sid, ref)


def test_only_blocking_tickets_of_this_document_in_this_session_count(migrated_db):
    sid, other_sid = _new_session(migrated_db), _new_session(migrated_db)
    ref, other_doc = _new_document(migrated_db), _new_document(migrated_db)
    item = _item_in(migrated_db, sid)
    _ticket(migrated_db, item, ref.document_id, severity="WARNING", error_code="POTENTIAL_GAP")  # WARNING
    _ticket(migrated_db, item, other_doc.document_id)  # 다른 문서
    _ticket(migrated_db, item, None)  # 문서를 지정하지 않은 티켓
    _ticket(migrated_db, _item_in(migrated_db, other_sid), ref.document_id)  # 다른 세션
    _approve(migrated_db, sid, ref)


def test_existing_approval_is_not_revoked_by_a_new_ticket(migrated_db):
    # 조건 A는 '승인할 때'만 봅니다. 이미 한 승인을 자동으로 무효화하지 않습니다 (무효화는 QA가 사유와 함께)
    sid = _new_session(migrated_db)
    ref = _new_document(migrated_db)
    _approve(migrated_db, sid, ref)
    _ticket(migrated_db, _item_in(migrated_db, sid), ref.document_id)
    assert _gate(migrated_db, sid, [ref]).allowed == (ref,)
