"""테스트용 담당자·책임자 (담당: 신예림).

contracts §3.1: ASSIGNED부터 담당자·책임자가 필수입니다 (DB CHECK ck_action_items_assignee_required_after_confirm).
테스트에서 Action Item을 ASSIGNED 이후 상태로 직접 만들 때 이 값을 함께 넣으세요.
    ActionItem(..., status="COLLECTING", **test_assignment(session))
테스트 전용 2명(t-reviewer, t-assignee)을 없을 때만 만듭니다. 시연 인원(seed_people)과 겹치지 않습니다.
"""

from app.db.models import Person

TEST_REVIEWER = "t-reviewer"
TEST_ASSIGNEE = "t-assignee"


def test_assignment(session) -> dict:
    if session.get(Person, TEST_REVIEWER) is None:
        session.add(Person(person_id=TEST_REVIEWER, name="테스트 책임자", department_code="QA", roles=["REVIEWER"]))
        session.flush()
    if session.get(Person, TEST_ASSIGNEE) is None:
        session.add(Person(person_id=TEST_ASSIGNEE, name="테스트 담당자", department_code="VALIDATION",
                           roles=["ASSIGNEE"], reviewer_id=TEST_REVIEWER))  # fmt: skip
        session.flush()
    return {"assignee_id": TEST_ASSIGNEE, "reviewer_id": TEST_REVIEWER}


test_assignment.__test__ = False  # pytest가 테스트 함수로 수집하지 않게


TEST_AUDITOR_CODE = "Z"  # 시연 시드(A·B)와 겹치지 않게


def test_auditor(session, audit_session_id):
    """감사 요청은 요청한 감사관이 필수입니다 (contracts §3.1, audit_requests.auditor_id NOT NULL).
    테스트에서 AuditRequest를 DB에 직접 만들 때 그 세션의 테스트 감사관 Z를 없을 때만 만들어 id를 돌려줍니다.
        AuditRequest(audit_session_id=sid, auditor_id=test_auditor(session, sid), raw_text=...)
    """
    from sqlalchemy import select

    from app.db.models import Auditor

    found = session.scalar(select(Auditor).where(Auditor.audit_session_id == audit_session_id,
                                                 Auditor.code == TEST_AUDITOR_CODE))  # fmt: skip
    if found is None:
        found = Auditor(audit_session_id=audit_session_id, code=TEST_AUDITOR_CODE, name="테스트 감사관")
        session.add(found)
        session.flush()
    return found.auditor_id


test_auditor.__test__ = False


def qa_approved(session, item) -> None:
    """일정 배치 전제: AUDIT_READY 건은 그 건의 QA 승인 기록 + 제출 증빙이 모두 공개 승인(ACTIVE)돼야 QA 승인으로 봅니다.
    테스트에서 AUDIT_READY 건을 직접 만들 때 이걸 불러 문서 1건 + 제출 + 공개 승인 + 건별 QA 승인 기록을 함께 만듭니다
    (이벤트는 남기지 않음). 2026-11-14: 건별 QA 승인 기록(qa_approved_by·at, 마이그레이션 9d4f7b2e6c18) 추가."""
    import uuid
    from datetime import UTC, date, datetime

    from app.db.models import Document, EvidenceSelection, ReleaseApproval

    sha, key = "0" * 64, uuid.uuid4().hex[:8]
    doc = Document(
        id=uuid.uuid4(), doc_key=f"T-QA-{key}", document_number=f"VR-T-{key}", version="v1.0", sha256=sha,
        title="테스트 증빙", document_type="Validation", approval_status="APPROVED", file_name="t.pdf",
        effective_from=date(2025, 1, 1), owner_department="QA", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
    )  # fmt: skip
    session.add(doc)
    session.flush()
    session.add(EvidenceSelection(action_item_id=item.id, document_id=doc.id, document_version="v1.0", document_sha256=sha,
                                  status="SUBMITTED", selected_by=item.assignee_id))  # fmt: skip
    session.add(ReleaseApproval(audit_session_id=item.audit_session_id, document_id=doc.id, document_version="v1.0",
                                document_sha256=sha, status="ACTIVE", approved_by="qa-test"))  # fmt: skip
    item.qa_approved_by, item.qa_approved_at = "qa-test", datetime.now(UTC)
    session.flush()
