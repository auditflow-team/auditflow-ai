"""증빙 선택·제외·제출·검증 DB 통합 테스트."""

import uuid
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditRequest, AuditSession, ErrorTicket, EvidenceSelection
from app.db.models import Document
from app.governance.actor_check import ActorRejected
from app.governance.audit_trail import ActorContext, list_events
from app.governance.evidence import EvidenceError, exclude_evidence, select_evidence, submit_evidence
from app.governance.rule_engine import DocRef
from app.governance.state_machine import InvalidTransition, StaleVersion, transition_error_ticket
from support_people import test_assignment, test_auditor

ACTOR = ActorContext("val-1", "DEPARTMENT_OWNER", "VALIDATION")
REQUIRED = ("VALIDATION",)  # Action Item 요청 증빙 코드 (Matrix v1: 자기 자신만 필수)


class _CleanPage:
    """파서가 연결된 운영 상태를 흉내 내는 가짜 페이지 (본문에 누락 표현 없음)."""

    def __init__(self, ref):
        self.document, self.page, self.text, self.parser_version = ref, 1, "정상 본문", "parser-test-1"


def clean_pages(ref):
    return [_CleanPage(ref)]


def _new_item(engine, status="ASSIGNED", **scope) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 Validation 자료")
        s.add(req)
        s.flush()
        values = dict(product_code="P-01", lot_code="L-2507", change_number="CHG-2507")
        values.update(scope)
        item = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="VR 제출", source="LLM", status=status,
            **{**test_assignment(s), **values},
        )
        s.add(item)
        s.flush()
        return item.id


def _new_doc(engine, **overrides) -> DocRef:
    doc_id = uuid.uuid4()
    values = dict(
        id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}",
        version="v1.0", sha256=doc_id.hex * 2, file_name=None, title="Validation Report",
        document_type="Validation", evidence_type_code="VALIDATION", approval_status="APPROVED", effective_from=date(2025, 8, 1),
        product_code="P-01", lot_code="L-2507", change_number="CHG-2507", owner_department="VALIDATION",
        disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
    )  # fmt: skip
    values.update(overrides)
    with Session(engine) as s, s.begin():
        s.add(Document(**values))
    return DocRef(doc_id, values["version"], values["sha256"])


def _select(engine, item_id, ref, actor=ACTOR, **kw):
    with Session(engine) as s, s.begin():
        return select_evidence(s, item_id, ref, actor=actor, **kw).id


def _set_request_codes(engine, item_id, required):
    """제출 직전에 Action Item의 요청 증빙 코드를 정합니다. None이면 요청 코드 없음([]) → Matrix 판단 불가."""
    with Session(engine) as s, s.begin():
        s.get(ActionItem, item_id).evidence_type_codes = list(required) if required is not None else []


def _submit(engine, item_id, required=REQUIRED, actor=ACTOR, **kw):
    kw.setdefault("page_source", clean_pages)  # 기본은 파서 연결 상태. 미연결은 page_source=None으로 명시
    _set_request_codes(engine, item_id, required)
    with Session(engine) as s, s.begin():
        return submit_evidence(s, item_id, actor=actor, **kw)


def _status(engine, item_id) -> str:
    with Session(engine) as s:
        return s.get(ActionItem, item_id).status


def _tickets(engine, item_id) -> list[ErrorTicket]:
    with Session(engine) as s:
        return list(s.scalars(select(ErrorTicket).where(ErrorTicket.action_item_id == item_id)))


def _event_types(engine, item_id) -> list[str]:
    """업무 이벤트 (상태 변경 이벤트 ACTION_ITEM_STATUS_CHANGED는 _status_changes로 따로 확인)."""
    with Session(engine) as s:
        sid = s.get(ActionItem, item_id).audit_session_id
        return [e.event_type for e in list_events(s, audit_session_id=sid, limit=500)
                if e.event_type != "ACTION_ITEM_STATUS_CHANGED"]  # fmt: skip


def _status_changes(engine, item_id) -> list[tuple[str, str]]:
    with Session(engine) as s:
        return [(e.payload["before"], e.payload["after"])
                for e in list_events(s, entity_type="action_item", entity_id=item_id, event_types=["ACTION_ITEM_STATUS_CHANGED"])]  # fmt: skip


def _move_ticket_to_recheck(engine, ticket_id):
    for to in ("ASSIGNED", "FIX_IN_PROGRESS", "RECHECK"):
        with Session(engine) as s, s.begin():
            transition_error_ticket(s, ticket_id, to, actor=ACTOR, assigned_department="VALIDATION")


# ---------- 선택 · 제외 ----------


def test_first_selection_starts_collecting_and_keeps_snapshot(migrated_db):
    item_id = _new_item(migrated_db)
    ref = _new_doc(migrated_db)
    sel_id = _select(migrated_db, item_id, ref)
    assert _status(migrated_db, item_id) == "COLLECTING"
    with Session(migrated_db) as s:
        sel = s.get(EvidenceSelection, sel_id)
        assert (sel.document_version, sel.document_sha256, sel.status) == (ref.version, ref.sha256, "SELECTED")
        assert sel.selected_by == ACTOR.actor_id
    assert _event_types(migrated_db, item_id) == ["EVIDENCE_SELECTED"]
    assert _status_changes(migrated_db, item_id) == [("ASSIGNED", "COLLECTING")]  # 첫 선택 → 수집 시작도 상태 변경 기록


def test_manual_attachment_is_recorded_as_attached(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db), attached_manually=True)
    assert _event_types(migrated_db, item_id) == ["EVIDENCE_ATTACHED"]


def test_selection_is_rejected_when_invalid(migrated_db):
    item_id = _new_item(migrated_db)
    ref = _new_doc(migrated_db)
    _select(migrated_db, item_id, ref)
    with pytest.raises(EvidenceError, match="이미"):
        _select(migrated_db, item_id, ref)
    with pytest.raises(ActorRejected, match="허용 범위"):  # 없는 문서도 범위 밖과 같은 403 (존재 여부 비노출)
        _select(migrated_db, item_id, DocRef(uuid.uuid4(), "v1.0", "a" * 64))
    with pytest.raises(EvidenceError, match="해시"):
        _select(migrated_db, item_id, DocRef(_new_doc(migrated_db, sha256=None).document_id, "v1.0", None))
    draft_item = _new_item(migrated_db, status="DRAFT")
    with pytest.raises(EvidenceError, match="DRAFT"):
        _select(migrated_db, draft_item, ref)


def test_exclude_needs_reason_and_excluded_doc_is_not_validated(migrated_db):
    item_id = _new_item(migrated_db)
    good = _new_doc(migrated_db)
    bad = _new_doc(migrated_db, approval_status="DRAFT")
    _select(migrated_db, item_id, good)
    _select(migrated_db, item_id, bad)
    with Session(migrated_db) as s:
        with pytest.raises(EvidenceError, match="사유"):
            exclude_evidence(s, item_id, bad.document_id, actor=ACTOR, reason=" ")
    with Session(migrated_db) as s, s.begin():
        exclude_evidence(s, item_id, bad.document_id, actor=ACTOR, reason="초안 문서")

    result = _submit(migrated_db, item_id)
    assert result.validation.passed
    assert result.action_item_status == "QA_REVIEW"
    assert "EVIDENCE_EXCLUDED" in _event_types(migrated_db, item_id)


def test_excluded_doc_can_be_selected_again(migrated_db):
    item_id = _new_item(migrated_db)
    ref = _new_doc(migrated_db)
    first = _select(migrated_db, item_id, ref)
    with Session(migrated_db) as s, s.begin():
        exclude_evidence(s, item_id, ref.document_id, actor=ACTOR, reason="잘못 고름")
    assert _select(migrated_db, item_id, ref) == first  # 같은 행을 되살림
    with Session(migrated_db) as s:
        sel = s.get(EvidenceSelection, first)
        assert (sel.status, sel.exclusion_reason) == ("SELECTED", None)


# ---------- 제출 · 검증 ----------


def test_valid_submission_goes_to_qa_review(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db))
    result = _submit(migrated_db, item_id)
    assert result.validation.passed and result.created_tickets == ()
    assert _status(migrated_db, item_id) == "QA_REVIEW"
    assert _event_types(migrated_db, item_id)[-2:] == ["EVIDENCE_SUBMITTED", "VALIDATION_RUN"]
    assert _status_changes(migrated_db, item_id)[-2:] == [("COLLECTING", "SUBMITTED"), ("SUBMITTED", "QA_REVIEW")]
    with Session(migrated_db) as s:
        assert {sel.status for sel in s.scalars(select(EvidenceSelection))} == {"SUBMITTED"}


def test_blocking_finding_creates_ticket_and_returns_to_collecting(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db, approval_status="DRAFT"))
    result = _submit(migrated_db, item_id)
    assert not result.validation.passed
    assert result.action_item_status == "COLLECTING"
    [ticket] = _tickets(migrated_db, item_id)
    assert (ticket.error_code, ticket.severity, ticket.status) == ("UNAPPROVED", "BLOCKING", "OPEN")
    assert ticket.rule_set_version == result.validation.rule_set_version


def test_resubmitting_same_error_does_not_duplicate_tickets(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db, approval_status="DRAFT"))
    _submit(migrated_db, item_id)
    second = _submit(migrated_db, item_id)
    assert second.created_tickets == ()
    assert len(_tickets(migrated_db, item_id)) == 1


def test_fix_loop_resolves_ticket_and_reaches_qa_review(migrated_db):
    item_id = _new_item(migrated_db)
    bad = _new_doc(migrated_db, approval_status="DRAFT")
    _select(migrated_db, item_id, bad)
    [ticket_id] = _submit(migrated_db, item_id).created_tickets

    _move_ticket_to_recheck(migrated_db, ticket_id)  # 담당 부서가 고쳤다고 표시
    with Session(migrated_db) as s, s.begin():
        exclude_evidence(s, item_id, bad.document_id, actor=ACTOR, reason="승인본으로 교체")
    _select(migrated_db, item_id, _new_doc(migrated_db))

    result = _submit(migrated_db, item_id)
    assert result.resolved_tickets == (ticket_id,)
    assert result.action_item_status == "QA_REVIEW"
    [ticket] = _tickets(migrated_db, item_id)
    assert ticket.status == "RESOLVED"


def test_recheck_with_same_error_goes_back_to_fix(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db, approval_status="DRAFT"))
    [ticket_id] = _submit(migrated_db, item_id).created_tickets
    _move_ticket_to_recheck(migrated_db, ticket_id)  # 고쳤다고 했지만 실제로는 그대로

    result = _submit(migrated_db, item_id)
    assert result.reopened_tickets == (ticket_id,)
    assert result.action_item_status == "COLLECTING"
    assert _tickets(migrated_db, item_id)[0].status == "FIX_IN_PROGRESS"


def test_resubmit_rechecks_rule_ticket_and_resolves_when_error_is_gone(migrated_db):
    # 2026-11-13: 다시 제출 = 규칙 오류의 재검증 요청. 사람이 RECHECK로 옮기지 않아도 오류가 사라지면 해결되고 QA로 감
    item_id = _new_item(migrated_db)
    bad = _new_doc(migrated_db, approval_status="DRAFT")
    _select(migrated_db, item_id, bad)
    _submit(migrated_db, item_id)
    with Session(migrated_db) as s, s.begin():
        exclude_evidence(s, item_id, bad.document_id, actor=ACTOR, reason="교체")
    _select(migrated_db, item_id, _new_doc(migrated_db))
    result = _submit(migrated_db, item_id)
    assert result.validation.passed
    assert result.action_item_status == "QA_REVIEW"
    assert [t.status for t in _tickets(migrated_db, item_id)] == ["RESOLVED"]
    assert len(result.resolved_tickets) == 1


def test_nothing_selected_is_doc_missing(migrated_db):
    item_id = _new_item(migrated_db, status="COLLECTING")
    result = _submit(migrated_db, item_id)
    assert [t.error_code for t in _tickets(migrated_db, item_id)] == ["DOC_MISSING"]
    assert result.action_item_status == "COLLECTING"


def test_warning_creates_ticket_but_does_not_block(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db))
    result = _submit(migrated_db, item_id, required=None)
    [ticket] = _tickets(migrated_db, item_id)
    assert (ticket.error_code, ticket.severity) == ("POTENTIAL_GAP", "WARNING")
    assert result.action_item_status == "QA_REVIEW"


def test_hash_differing_from_registry_is_wrong_version(migrated_db):
    item_id = _new_item(migrated_db)
    ref = _new_doc(migrated_db)
    _select(migrated_db, item_id, DocRef(ref.document_id, ref.version, "f" * 64))
    _submit(migrated_db, item_id)
    assert "WRONG_VERSION" in {t.error_code for t in _tickets(migrated_db, item_id)}


def test_stale_version_changes_nothing(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db))
    with pytest.raises(StaleVersion):
        _submit(migrated_db, item_id, expected_row_version=1)
    assert _status(migrated_db, item_id) == "COLLECTING"
    assert "VALIDATION_RUN" not in _event_types(migrated_db, item_id)


def test_cannot_submit_or_change_evidence_outside_collecting(migrated_db):
    item_id = _new_item(migrated_db)
    ref = _new_doc(migrated_db)
    _select(migrated_db, item_id, ref)
    _submit(migrated_db, item_id)  # → QA_REVIEW
    with pytest.raises(InvalidTransition):
        _submit(migrated_db, item_id)
    with pytest.raises(EvidenceError):
        _select(migrated_db, item_id, _new_doc(migrated_db))


# ---------- 검증 범위는 저장된 Action Item 값으로 ----------


def test_scope_comes_from_action_item(migrated_db):
    item_id = _new_item(migrated_db, lot_code="L-2508")  # 문서는 L-2507
    _select(migrated_db, item_id, _new_doc(migrated_db))
    _submit(migrated_db, item_id)
    assert {t.error_code for t in _tickets(migrated_db, item_id)} == {"SCOPE_MISMATCH"}


def test_unrestricted_scope_is_not_checked_and_is_recorded(migrated_db):
    item_id = _new_item(migrated_db, lot_code=None)  # 확정 단계에서 Lot '제한 없음'으로 확정된 상태
    _select(migrated_db, item_id, _new_doc(migrated_db, lot_code="L-9999"))
    result = _submit(migrated_db, item_id)
    assert result.validation.passed
    with Session(migrated_db) as s:
        sid = s.get(ActionItem, item_id).audit_session_id
        [run] = [e for e in list_events(s, audit_session_id=sid, limit=500) if e.event_type == "VALIDATION_RUN"]
    assert run.payload["unrestricted_scope_fields"] == ["lot_code"]
    assert run.payload["reference_date"] == "2026-11-05"


# ---------- 본문 검사 (Context Checker) 연결 ----------

from dataclasses import dataclass as _dc  # noqa: E402


@_dc(frozen=True)
class _Page:
    document: DocRef
    page: int
    text: str
    parser_version: str = "parser-test-1"


def _validation_run(engine, item_id):
    with Session(engine) as s:
        sid = s.get(ActionItem, item_id).audit_session_id
        return [e for e in list_events(s, audit_session_id=sid, limit=500) if e.event_type == "VALIDATION_RUN"][-1]


def test_body_stated_omission_blocks_submission(migrated_db):
    item_id = _new_item(migrated_db)
    ref = _new_doc(migrated_db)
    _select(migrated_db, item_id, ref)
    result = _submit(migrated_db, item_id, page_source=lambda r: [_Page(r, 1, "원자료 일부가 누락되어 있다")])
    assert result.action_item_status == "COLLECTING"
    assert {(t.error_code, t.rule_id) for t in _tickets(migrated_db, item_id)} == {("DOC_MISSING", "CTX-03")}
    ctx = _validation_run(migrated_db, item_id).payload["context_check"]
    assert ctx["status"] == "RUN" and ctx["parser_versions"] == {str(ref.document_id): ["parser-test-1"]}


def test_clean_body_passes_and_not_connected_is_recorded(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db))
    assert _submit(migrated_db, item_id, page_source=lambda r: [_Page(r, 1, "정상 본문")]).action_item_status == "QA_REVIEW"

    other = _new_item(migrated_db)
    _select(migrated_db, other, _new_doc(migrated_db))
    _submit(migrated_db, other, page_source=None)  # 파서 미연결
    assert _validation_run(migrated_db, other).payload["context_check"]["status"] == "NOT_CONNECTED"
    # 미연결은 조용히 넘어가지 않고 사람 확인 경고(WARNING)를 남김. 진행은 막지 않음 (2026-11-05 유수환 요청)
    [gap] = _tickets(migrated_db, other)
    assert (gap.error_code, gap.severity, gap.rule_id, gap.document_id) == ("POTENTIAL_GAP", "WARNING", "CTX-NA", None)
    assert _status(migrated_db, other) == "QA_REVIEW"


def test_parser_error_leaves_warning_for_human(migrated_db):
    item_id = _new_item(migrated_db)
    ref = _new_doc(migrated_db)
    _select(migrated_db, item_id, ref)

    def broken(r):
        raise LookupError("미파싱")

    result = _submit(migrated_db, item_id, page_source=broken)
    [ticket] = _tickets(migrated_db, item_id)
    assert (ticket.error_code, ticket.severity, ticket.rule_id) == ("POTENTIAL_GAP", "WARNING", "CTX-00")
    assert result.action_item_status == "QA_REVIEW"  # WARNING은 막지 않고 QA가 확인
    assert _validation_run(migrated_db, item_id).payload["context_check"]["unavailable_documents"] == [str(ref.document_id)]


# ---------- 필수 증빙: Required Evidence Matrix (REQ-01) ----------


def test_required_code_missing_blocks_and_matrix_version_is_recorded(migrated_db):
    from app.master_data import MATRIX_VERSION

    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db))  # VALIDATION 문서만 제출
    result = _submit(migrated_db, item_id, required=("VALIDATION", "STABILITY"))
    assert result.action_item_status == "COLLECTING"
    assert [(t.error_code, t.rule_id) for t in _tickets(migrated_db, item_id)] == [("DOC_MISSING", "REQ-01")]
    record = _validation_run(migrated_db, item_id).payload["required_evidence"]
    assert record == {
        "matrix_version": MATRIX_VERSION,
        "requested_codes": ["VALIDATION", "STABILITY"],
        "required_codes": ["STABILITY", "VALIDATION"],
        "undetermined_codes": [],  # 2026-11-11 추가: 판단할 수 없는 요청 코드
    }


@pytest.mark.parametrize("code", [None, "OTHER"])
def test_null_or_other_document_does_not_satisfy(migrated_db, code):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db, evidence_type_code=code))
    _submit(migrated_db, item_id)  # VALIDATION 요청
    assert ("DOC_MISSING", "REQ-01") in {(t.error_code, t.rule_id) for t in _tickets(migrated_db, item_id)}


def test_unknown_request_code_is_warning_not_pass(migrated_db):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db))
    _submit(migrated_db, item_id, required=("NOT_A_CODE",))  # Matrix에 없는 코드 → 판단 불가(undetermined)
    [ticket] = _tickets(migrated_db, item_id)
    assert (ticket.error_code, ticket.rule_id, ticket.severity) == ("POTENTIAL_GAP", "REQ-02", "WARNING")
    record = _validation_run(migrated_db, item_id).payload["required_evidence"]
    assert (record["required_codes"], record["undetermined_codes"]) == ([], ["NOT_A_CODE"])


@pytest.mark.parametrize(("requested", "expected"), [
    # 2026-11-11 안건 5 (유수환 발견): OTHER가 섞여도 나머지 코드는 정상 검사
    (("STABILITY", "OTHER"), {("DOC_MISSING", "REQ-01"), ("POTENTIAL_GAP", "REQ-02")}),  # STABILITY 누락 → 막힘
    (("VALIDATION", "OTHER"), {("POTENTIAL_GAP", "REQ-02")}),  # 필수는 채움 → OTHER 부분 경고만
])
def test_other_in_request_does_not_skip_known_codes(migrated_db, requested, expected):
    item_id = _new_item(migrated_db)
    _select(migrated_db, item_id, _new_doc(migrated_db))  # VALIDATION 문서
    result = _submit(migrated_db, item_id, required=requested)
    assert {(t.error_code, t.rule_id) for t in _tickets(migrated_db, item_id)} == expected
    assert result.action_item_status == ("COLLECTING" if ("DOC_MISSING", "REQ-01") in expected else "QA_REVIEW")
    record = _validation_run(migrated_db, item_id).payload["required_evidence"]
    assert record["undetermined_codes"] == ["OTHER"]


LIMITED = ActorContext("demo-limited", "ASSIGNEE", "VALIDATION")  # 예전 '제한 사용자' — 2026-11-12부터 모든 문서 열람


def test_any_staff_member_can_select_and_submit_restricted_documents(migrated_db):
    """2026-11-12: 사람별 열람 권한표 삭제 — 제한 문서도 누구나 증빙으로 고르고 제출 (외부 공개는 Release Gate가 따로)."""
    item_id = _new_item(migrated_db)
    restricted = _new_doc(migrated_db, disclosure_class="RESTRICTED")
    _select(migrated_db, item_id, restricted, actor=LIMITED)
    assert _submit(migrated_db, item_id, actor=LIMITED).action_item_status in ("QA_REVIEW", "COLLECTING")


def test_unregistered_document_is_403_without_revealing_existence(migrated_db):
    item_id = _new_item(migrated_db)
    unknown = DocRef(uuid.uuid4(), "v1.0", "a" * 64)
    with pytest.raises(ActorRejected, match="허용 범위") as exc:
        _select(migrated_db, item_id, unknown, actor=LIMITED)
    assert exc.value.reason == "OUTSIDE_ACL_SCOPE"


def test_unregistered_or_admin_cannot_select(migrated_db):
    item_id, ref = _new_item(migrated_db), _new_doc(migrated_db)
    # 미등록 사용자는 API 공통 요청 주체 확인(get_actor, people 표)이 먼저 막습니다 — test_governance_api의 조회·변경 경로 테스트
    for actor, reason in [(ActorContext("admin-1", "ADMIN", None), "NO_DOCUMENT_ACCESS")]:
        with pytest.raises(ActorRejected) as exc:
            _select(migrated_db, item_id, ref, actor=actor)
        assert exc.value.reason == reason
