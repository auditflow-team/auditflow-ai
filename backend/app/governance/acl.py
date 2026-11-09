"""ACL — 검색 허용 문서 범위 (담당: 신예림). contracts §5-A 권한.

검색 서비스(최윤지, app.search.service.AclProvider)가 호출합니다.
    search_allowed_document_ids(session, actor, action_item) -> frozenset[UUID]

원칙 (2026-11-06 최윤지·신예림 합의)
- 기본 거부: **명시적으로 등록한 사용자만**, 그 사용자에게 **명시한 공개 등급**의 문서만 허용합니다.
  등록되지 않은 사용자를 '빈 결과'로 처리하지 않고 AclDenied를 냅니다 (검색 API에서 403).
- 빈 frozenset은 "권한 계산은 했고 허용 문서가 없다"는 뜻일 때만 나옵니다.
- 허용 범위는 담당 부서·부서 매핑이나 역할 값(§1)으로 계산하지 않습니다. 사용자 권한 + 문서 공개 등급으로 계산합니다.
- 검색 허용은 외부 공개 허용이 아닙니다. 외부 공개는 Release Gate가 매번 다시 판정합니다.

[MOCK] 사용자별 권한 정책은 아직 확정 전(TBD)이라, 아래 MOCK_SEARCH_GRANTS의 테스트 사용자로만 검증합니다.
실제 권한 정책이 정해지면 이 표를 그 정책으로 바꿉니다. 함수 모양은 그대로 둡니다.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import DisclosureClass as DC
from app.db.models import ActionItem, Document
from app.governance.audit_trail import ActorContext


class AclDenied(Exception):
    """요청 주체가 권한 계산 대상이 아님 (등록되지 않은 사용자 등). 빈 결과로 바꾸지 않습니다."""


_ALL_CLASSES = frozenset({DC.AUDIT_DISCLOSABLE, DC.RESTRICTED, DC.INTERNAL_ONLY})

# 시연 인원 (people 시드, 유수환) — 2026-11-06 세 명 합의: 9명 모두 3종.
# 함정 문서(제한 공개 등)도 검색돼야 Rule Engine·Release Gate가 막는 장면을 보여줄 수 있음. 외부 공개는 Release Gate가 따로 판정.
# admin-1(ADMIN)은 문서 권한이 없으므로 넣지 않음 (contracts §1).
DEMO_PEOPLE = ("qa-1", "qa-2", "val-1", "val-2", "prd-1", "prd-2", "scribe-1", "lead-1", "head-1")

# [MOCK] 사용자별 검색 허용 공개 등급. 여기에 없는 사용자는 거부됩니다. 실제 권한 정책은 TBD (contracts §9)
MOCK_SEARCH_GRANTS: Mapping[str, frozenset[str]] = {
    **{person_id: _ALL_CLASSES for person_id in DEMO_PEOPLE},
    # 테스트용: 전부 허용 / 권한 차이 검증용(감사 공개 가능 문서만, 차단 테스트 유지 — 최윤지 요청)
    "demo-user": _ALL_CLASSES,
    "demo-limited": frozenset({DC.AUDIT_DISCLOSABLE}),
}

_KNOWN_CLASSES = frozenset(DC)


def _classes_for(actor: ActorContext, grants: Mapping[str, frozenset[str]]) -> frozenset[str]:
    if not actor.actor_id or actor.actor_id not in grants:
        raise AclDenied(f"검색 권한이 등록되지 않은 사용자입니다: {actor.actor_id!r}")
    classes = frozenset(grants[actor.actor_id])
    unknown = classes - _KNOWN_CLASSES
    if unknown:  # 표 작성 실수를 조용히 넘기지 않음
        raise AclDenied(f"권한 표에 없는 공개 등급이 있습니다: {sorted(unknown)}")
    return classes


def ensure_search_grant(actor: ActorContext, *, grants: Mapping[str, frozenset[str]] = MOCK_SEARCH_GRANTS) -> None:
    """문서·Action Item을 조회하기 **전에** 부릅니다. 권한 없는 사용자가 404·403 차이로 존재 여부를 알지 못하게 (최윤지 요청)."""
    _classes_for(actor, grants)


def search_allowed_document_ids(
    session: Session,
    actor: ActorContext,
    action_item: ActionItem,
    *,
    grants: Mapping[str, frozenset[str]] = MOCK_SEARCH_GRANTS,
) -> frozenset[uuid.UUID]:
    """검색에서 보여줘도 되는 문서 ID 집합.

    action_item은 인터페이스 합의대로 받지만, 지금 정책은 Action Item에 따라 달라지지 않습니다
    (범위 필터는 검색 서비스가 Action Item 범위 칸으로 따로 적용). 공개 등급이 비어 있거나 모르는 값인 문서는 제외합니다.
    """
    if action_item is None:
        raise AclDenied("Action Item 없이 검색 권한을 계산할 수 없습니다")
    classes = _classes_for(actor, grants)
    if not classes:
        return frozenset()
    rows = session.scalars(select(Document.id).where(Document.disclosure_class.in_(sorted(classes))))
    return frozenset(rows)


def readable_document_ids(
    session: Session,
    actor: ActorContext,
    document_ids,
    *,
    grants: Mapping[str, frozenset[str]] = MOCK_SEARCH_GRANTS,
) -> frozenset[uuid.UUID]:
    """주어진 문서 중 이 사람이 검색 허용 범위 안에서 볼 수 있는 것. 검색 권한이 없으면 빈 집합 (조회 응답 가리기용).

    본문 일부가 들어간 티켓 메시지 같은 값을 응답에 넣기 전에 씁니다. 거부(예외)가 아니라 '가릴 대상'을 고르는 용도.
    """
    ids = {d for d in document_ids if d is not None}
    if not ids:
        return frozenset()
    try:
        classes = _classes_for(actor, grants)
    except AclDenied:
        return frozenset()
    if not classes:
        return frozenset()
    rows = session.scalars(select(Document.id).where(Document.id.in_(ids), Document.disclosure_class.in_(sorted(classes))))
    return frozenset(rows)
