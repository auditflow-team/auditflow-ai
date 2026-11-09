"""공통 요청 주체 확인 (담당: 신예림). contracts §1, docs/proposal-people-registry.md §3 (2026-11-06 합의).

모든 API 앞에서 요청 주체(actor)가 인원 등록표(people)에 맞는지 확인합니다. 어긋나면 403 (fail-closed).
    미등록 · 비활성 · 계약에 없는 역할 · 요청 role이 그 사람의 등록 역할에 없음 → ActorRejected

[적용 전] 2026-11-06 결정: 함수만 먼저 두고 API에는 아직 연결하지 않습니다.
  people에 시연 인원 시드(유수환)가 들어가고, 화면의 임시 사용자(demo-user / 역할 TBD)가 등록 인원으로 바뀐 뒤
  API에 연결합니다. 지금 연결하면 Back Room·PDF 열람이 모두 403이 됩니다.

- 헤더의 부서 값은 믿지 않습니다. 부서는 등록표 값(Person.department_code)을 씁니다.
- 검색 허용 범위는 여기서 정하지 않습니다 (역할과 분리, acl.search_allowed_document_ids).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.enums import Role
from app.db.models import Person
from app.governance.audit_trail import ActorContext


class ActorRejected(Exception):
    """403. reason: NOT_REGISTERED · INACTIVE · UNKNOWN_ROLE · ROLE_NOT_REGISTERED · NO_DOCUMENT_ACCESS ·
    ROLE_NOT_ALLOWED · NOT_ITEM_REVIEWER · NOT_ITEM_ASSIGNEE · OUTSIDE_ACL_SCOPE"""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


_ROLES = frozenset(Role)

# 문서 열람·제시·검색 권한이 없는 역할 (contracts §1: ADMIN은 인원 관리만)
NO_DOCUMENT_ACCESS_ROLES = frozenset({Role.ADMIN})


def verify_actor(session: Session, actor: ActorContext) -> Person:
    """등록·활성·역할을 확인하고 등록된 사람을 돌려줍니다. 하나라도 어긋나면 ActorRejected."""
    if actor.role not in _ROLES:
        raise ActorRejected("UNKNOWN_ROLE", f"계약(§1)에 없는 역할입니다: {actor.role!r}")
    person = session.get(Person, actor.actor_id) if actor.actor_id else None
    if person is None:
        raise ActorRejected("NOT_REGISTERED", f"인원 등록표에 없는 사용자입니다: {actor.actor_id!r}")
    if not person.active:
        raise ActorRejected("INACTIVE", f"비활성화된 사용자입니다: {actor.actor_id}")
    if actor.role not in person.roles:
        raise ActorRejected("ROLE_NOT_REGISTERED", f"{actor.actor_id}에게 등록되지 않은 역할입니다: {actor.role}")
    return person


def ensure_document_access(actor: ActorContext) -> None:
    """문서 열람·제시·검색 전에 부릅니다. ADMIN은 문서 권한이 없습니다 (유수환 요청, contracts §1)."""
    if actor.role in NO_DOCUMENT_ACCESS_ROLES:
        raise ActorRejected("NO_DOCUMENT_ACCESS", f"{actor.role} 역할은 문서를 열람·제시·검색할 수 없습니다")


# ---------- 업무별 최소 역할 검사 (2026-11-09 ADR-011 합의: MVP에 넣음) ----------


def require_role(actor: ActorContext, role: Role) -> None:
    """이 업무를 할 수 있는 역할인지 (예: 공개 승인·무효화는 QA만, contracts §5-G)."""
    if actor.role != role:
        raise ActorRejected("ROLE_NOT_ALLOWED", f"{role} 역할만 할 수 있습니다 (요청 역할: {actor.role})")


def ensure_item_reviewer(reviewer_id: str | None, actor: ActorContext) -> None:
    """책임자 검토(QA_REVIEW) 결정은 그 Action Item의 책임자(reviewer_id)만 (P6, 2026-11-09 확정)."""
    if not reviewer_id or actor.actor_id != reviewer_id:
        raise ActorRejected("NOT_ITEM_REVIEWER", "이 Action Item의 책임자만 검토 결정을 할 수 있습니다")


def ensure_item_assignee(assignee_id: str | None, actor: ActorContext) -> None:
    """담당자 단계 문제 보고(OTHER)는 그 Action Item의 담당자(assignee_id)만 (2026-11-09 유수환 제안)."""
    if not assignee_id or actor.actor_id != assignee_id:
        raise ActorRejected("NOT_ITEM_ASSIGNEE", "이 Action Item의 담당자만 문제를 보고할 수 있습니다")
