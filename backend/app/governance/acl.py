"""사내 문서 열람 범위 (담당: 신예림, 2026-11-12 정책 변경 — 유수환 수정). contracts §5-A 권한.

검색 서비스(최윤지, app.search.service.AclProvider)와 증빙·PDF 열람·미리 검사·티켓 조회가 호출합니다.
    search_allowed_document_ids(session, actor, action_item) -> frozenset[UUID]

정책 (2026-11-12 팀 합의: "문서는 사내 모든 인원이 열람할 수 있다")
- 사람별 열람 권한표(이전 MOCK_SEARCH_GRANTS)는 없앴습니다. 등록된 활성 직원이면 **모든 문서**를 검색·열람합니다.
  등록·활성 여부는 모든 API의 공통 요청 주체 확인(get_actor → actor_check.verify_actor, people 표)이 먼저 막습니다.
- 그래도 막는 경우: 요청 주체가 비어 있음, **ADMIN** (contracts §1: 인원 관리 전용, 문서 권한 없음) → AclDenied (검색 API 403).
  빈 결과로 바꾸지 않습니다.
- **사내 열람 ≠ 외부 공개.** 감사관에게 보여 주기(문서 제시)·ZIP은 Release Gate가 매번 다시 판정합니다
  (문서 공개 등급 AUDIT_DISCLOSABLE만 + QA 공개 승인 ACTIVE, release_gate.py — 이번 변경과 무관하게 그대로).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import DisclosureClass as DC
from app.db.enums import Role
from app.db.models import ActionItem, Document
from app.governance.audit_trail import ActorContext


class AclDenied(Exception):
    """요청 주체가 문서를 볼 수 없음 (비어 있음, ADMIN). 빈 결과로 바꾸지 않습니다."""


_KNOWN_CLASSES = frozenset(DC)


def _check_reader(actor: ActorContext) -> None:
    if not actor.actor_id:
        raise AclDenied("요청 주체가 없습니다")
    if actor.role == Role.ADMIN.value:
        raise AclDenied(f"{actor.role} 역할은 문서를 열람할 수 없습니다 (인원 관리 전용, contracts §1)")


def ensure_search_grant(actor: ActorContext) -> None:
    """문서·Action Item을 조회하기 **전에** 부릅니다. 막히는 사람이 404·403 차이로 존재 여부를 알지 못하게 (최윤지 요청)."""
    _check_reader(actor)


def search_allowed_document_ids(session: Session, actor: ActorContext, action_item: ActionItem) -> frozenset[uuid.UUID]:
    """검색·열람해도 되는 문서 ID 집합 = 등록된 모든 문서 (공개 등급이 비어 있거나 모르는 값인 문서만 제외 — 데이터 오류 방지).

    action_item은 인터페이스 합의대로 받지만 정책은 Action Item에 따라 달라지지 않습니다
    (범위 필터는 검색 서비스가 Action Item 범위 칸으로 따로 적용).
    """
    if action_item is None:
        raise AclDenied("Action Item 없이 검색 권한을 계산할 수 없습니다")
    _check_reader(actor)
    rows = session.scalars(select(Document.id).where(Document.disclosure_class.in_(sorted(_KNOWN_CLASSES))))
    return frozenset(rows)


def readable_document_ids(session: Session, actor: ActorContext, document_ids) -> frozenset[uuid.UUID]:
    """주어진 문서 중 이 사람이 검색 허용 범위 안에서 볼 수 있는 것. 검색 권한이 없으면 빈 집합 (조회 응답 가리기용).

    본문 일부가 들어간 티켓 메시지 같은 값을 응답에 넣기 전에 씁니다. 거부(예외)가 아니라 '가릴 대상'을 고르는 용도.
    """
    ids = {d for d in document_ids if d is not None}
    if not ids:
        return frozenset()
    try:
        _check_reader(actor)
    except AclDenied:
        return frozenset()
    rows = session.scalars(select(Document.id).where(Document.id.in_(ids), Document.disclosure_class.in_(sorted(_KNOWN_CLASSES))))
    return frozenset(rows)
