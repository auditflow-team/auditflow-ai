"""시연 준비: 검색 없이도 시연 뒷부분(일정·제시·결과·종료·ZIP)을 보여 줄 수 있게 Action Item 2건을 미리 진행하고,
Top 5 확인·선택 장면용 1건을 배정 상태로 둡니다. (담당: 유수환)

검색(모델·색인)이 없는 PC에서는 증빙 후보를 받을 수 없어 '감사 대기' 건을 만들 수 없습니다. 이 스크립트는 그 구간만
**화면·API와 같은 서버 함수**로 대신 진행합니다. 새 판정 로직은 없습니다 — Rule Engine 검증, 상태 머신, 책임자 검토,
공개 승인, Audit Trail 기록이 모두 화면에서 한 것과 똑같이 일어납니다.

    A-01 Validation Report  → 증빙 제출 → 책임자 승인 → 공개 승인     = 감사 대기 + 공개 승인 (일정·제시·ZIP 바로 시연)
    A-02 Stability Test     → 증빙 제출                              = 책임자 검토 대기 (시연에서 책임자 승인·공개 승인을 직접)
    A-03 Deviation·CAPA     → 배정까지만                             = 배정됨 (시연에서 관련 문서 Top 5 확인·선택·제출을 직접)

- A-03은 증빙을 붙이지 않습니다. Top 5는 실제 검색(모델·색인)이 있는 환경에서만 나옵니다 (infra/e2e/README.md).
  S1 AI-03은 검색에 미승인(DOC-074)·제한(DOC-075) 문서가 섞여 나오고 제출 때 서버가 막는 장면을 보여 줄 수 있습니다.

- 문서는 tests/e2e/scenarios.json S1의 '정답 증빙'(relevant)입니다 (Rule Engine 기대값 PASS, 감사 공개 가능).
- 증빙은 검색 없이 붙였으므로 attached_manually=True로 남깁니다. 검색 기록(SEARCH_EXECUTED)은 없습니다.
- 본문 검사용 페이지(document_pages)를 이 4개 문서만 넣습니다 (없으면 POTENTIAL_GAP 경고가 남음).
- 기록자는 시연 인원입니다: 요청·확인 scribe-1, 증빙 제출 = 배정된 담당자, 책임자 승인 = 배정된 책임자, 공개 승인 qa-1(QA).
- 감사 요청 원문이 "[시연 준비]"로 시작합니다. 이미 있으면 아무것도 하지 않습니다 (여러 번 돌려도 같음).

사용법 (backend/ 폴더, seed_documents → seed_people → seed_demo_session 다음에):
    python -m scripts.seed_demo_progress --files dummy_data
"""

from __future__ import annotations

import argparse
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.action_items.assignment import confirm_and_assign
from app.api.action_items import add_with_display_no
from app.db.enums import ActionItemStatus as AIS
from app.db.enums import AuditSessionStatus
from app.db.models import ActionItem, AuditRequest, AuditSession, Auditor, Document, Person
from app.db.session import get_engine
from app.governance import evidence, release_gate, rule_engine, state_machine
from app.governance.actor_check import ActorRejected
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.document_pages import db_page_source
from scripts.seed_demo_session import DEMO_SESSION_ID

MARK = "[시연 준비]"
REQUEST_TEXT = f"{MARK} 2025년 7월 원자재 변경(CHG-2507) 건으로 Validation Report와 Stability Test 자료를 보여주세요. 관련 Deviation도 있었나요?"
SCOPE = {"product_code": "P-01", "lot_code": "L-2507", "change_number": "CHG-2507"}
SCRIBE = ActorContext("scribe-1", "SCRIBE", None)
QA = ActorContext("qa-1", "QA", "QA")


@dataclass(frozen=True)
class Plan:
    title: str
    evidence_type_codes: tuple[str, ...]
    doc_keys: tuple[str, ...]  # tests/e2e/scenarios.json S1 relevant (비어 있으면 배정까지만)
    release: bool  # True: 책임자 승인 + 공개 승인까지 / False: 제출(책임자 검토 대기)까지


PLANS = (
    Plan("Validation Report", ("VALIDATION",), ("DOC-036", "DOC-037"), release=True),
    Plan("Stability Test", ("STABILITY",), ("DOC-056", "DOC-058"), release=False),
    Plan("Deviation·CAPA", ("DEVIATION", "CAPA"), (), release=False),  # S1 AI-03 확인 후 유형, Top 5 시연용
)


class PrepError(RuntimeError):
    pass


def _person_actor(session: Session, person_id: str | None, role: str) -> ActorContext:
    person = session.get(Person, person_id) if person_id else None
    if person is None:
        raise PrepError(f"인원 {person_id}이(가) 없습니다 (seed_people 먼저)")
    return ActorContext(person.person_id, role, person.department_code)


def already_prepared(session: Session) -> bool:
    return session.scalar(
        select(AuditRequest.id).where(AuditRequest.audit_session_id == DEMO_SESSION_ID,
                                      AuditRequest.raw_text.startswith(MARK))
    ) is not None  # fmt: skip


def ingest_pages(session: Session, refs: list[rule_engine.DocRef], files_dir: Path) -> int:
    """선택한 문서만 document_pages에 넣습니다 (최윤지 scripts.ingest_document_pages 호출만)."""
    from scripts.ingest_document_pages import ingest_document  # pymupdf가 필요해 여기서 import

    db_name = session.execute(text("select current_database()")).scalar_one()
    for ref in refs:
        ingest_document(get_engine(), ref, files_dir, expected_database=db_name)
    return len(refs)


def prepare(session: Session) -> list[ActionItem]:
    """요청 1건 + Action Item 3건을 만들고 배정합니다. 호출자가 commit합니다."""
    audit_session = session.get(AuditSession, DEMO_SESSION_ID)
    if audit_session is None:
        raise PrepError("시연 감사 세션이 없습니다 (seed_demo_session 먼저)")
    if audit_session.status != AuditSessionStatus.ACTIVE.value:
        raise PrepError("시연 감사 세션이 종료돼 있습니다. 준비하려면 DB를 새로 만들어 주세요 (down -v 후 다시 시드)")
    auditor = session.scalar(select(Auditor).where(Auditor.audit_session_id == DEMO_SESSION_ID, Auditor.code == "A"))
    if auditor is None:
        raise PrepError("감사관 A가 없습니다 (seed_demo_session 먼저)")

    req = AuditRequest(audit_session_id=DEMO_SESSION_ID, auditor_id=auditor.auditor_id, raw_text=REQUEST_TEXT,
                       received_by=SCRIBE.actor_id)  # fmt: skip
    session.add(req)
    session.flush()
    record_event(session, event_type=EventType.AUDIT_REQUEST_CREATED, actor=SCRIBE, entity_type="audit_request",
                 entity_id=req.id, audit_session_id=DEMO_SESSION_ID,
                 payload={"raw_text": REQUEST_TEXT, "auditor_id": auditor.auditor_id, "auditor_code": auditor.code})  # fmt: skip

    items: list[ActionItem] = []
    for plan in PLANS:
        item = ActionItem(audit_session_id=DEMO_SESSION_ID, audit_request_id=req.id, title=plan.title,
                          description=f"{MARK} {plan.title}", evidence_type_codes=list(plan.evidence_type_codes),
                          status=AIS.DRAFT.value, source="MANUAL", **SCOPE)  # fmt: skip
        add_with_display_no(session, item, auditor.auditor_id)  # A-01, A-02, A-03
        session.flush()
        record_event(session, event_type=EventType.ACTION_ITEM_EDITED, actor=SCRIBE, entity_type="action_item",
                     entity_id=item.id, audit_session_id=DEMO_SESSION_ID,
                     payload={"change": "CREATED_MANUALLY",
                              "after": {"title": item.title, "evidence_type_codes": list(plan.evidence_type_codes), "source": "MANUAL"}})  # fmt: skip
        confirm_and_assign(session, item.id, actor=SCRIBE)  # DRAFT → CONFIRMED → ASSIGNED (부서·담당자·책임자 규칙)
        session.flush()
        session.refresh(item)
        items.append(item)
    return items


def progress(session: Session, items: list[ActionItem], files_dir: Path | None) -> None:
    """증빙 선택·제출(Rule Engine) → (A-01만) 책임자 승인 → 공개 승인. 문서가 없는 계획(A-03)은 건너뜁니다. 호출자가 commit합니다."""
    for plan, item in zip(PLANS, items, strict=True):
        if not plan.doc_keys:
            continue
        docs = [session.scalar(select(Document).where(Document.doc_key == k)) for k in plan.doc_keys]
        if any(d is None or not d.sha256 for d in docs):
            raise PrepError(f"{plan.doc_keys} 문서가 없거나 해시가 없습니다 (seed_documents --files 먼저)")
        refs = [rule_engine.DocRef(d.id, d.version, d.sha256) for d in docs]
        if files_dir is not None:
            ingest_pages(session, refs, files_dir)

        assignee = _person_actor(session, item.assignee_id, "ASSIGNEE")
        for ref in refs:
            evidence.select_evidence(session, item.id, ref, actor=assignee, attached_manually=True)
        session.flush()
        result = evidence.submit_evidence(session, item.id, actor=assignee, page_source=db_page_source(session))
        session.flush()
        session.refresh(item)
        if item.status != AIS.QA_REVIEW.value:
            raise PrepError(f"{item.display_no} 제출 후 검증을 통과하지 못했습니다 (지금: {item.status}, 결과: {result})")

        if plan.release:
            reviewer = _person_actor(session, item.reviewer_id, "REVIEWER")
            state_machine.decide_review(session, item.id, approve=True, actor=reviewer)
            session.flush()
            for ref in refs:
                release_gate.approve_release(session, audit_session_id=DEMO_SESSION_ID, document=ref, actor=QA,
                                             comment=f"{MARK} 시연용 공개 승인")  # fmt: skip
            session.flush()
            session.refresh(item)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="시연 준비: Action Item 2건을 감사 대기·검토 대기까지 진행, 1건은 배정만")
    parser.add_argument("--files", type=Path, help="PDF 폴더 (주면 4개 문서의 document_pages를 넣음, 권장)")
    args = parser.parse_args(argv)
    with Session(get_engine()) as session:
        try:
            with session.begin():  # 확인부터 진행까지 한 트랜잭션 — 실패하면 전부 되돌림
                if already_prepared(session):
                    print(f"[시연 준비] 이미 준비돼 있습니다 ({MARK} 요청이 있음). 아무것도 바꾸지 않았습니다.")
                    return 0
                items = prepare(session)
                progress(session, items, args.files)
        except (PrepError, state_machine.StateMachineError, release_gate.ReleaseError, ActorRejected) as exc:
            print(f"[시연 준비 실패] {exc} — 아무것도 저장하지 않았습니다", file=sys.stderr)
            return 1
        for item in items:
            session.refresh(item)
            print(f"[시연 준비] {item.display_no} {item.title}: {item.status} (담당 {item.assignee_id} / 책임 {item.reviewer_id})")
    print("[시연 준비 완료] A-01은 일정 배치·제시·ZIP을 바로, A-02는 책임자 승인·공개 승인부터, A-03은 관련 문서 Top 5 확인·선택부터 시연할 수 있습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
