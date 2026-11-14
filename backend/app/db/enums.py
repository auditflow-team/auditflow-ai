"""DB에 저장하는 코드 값.

표기는 docs/contracts.md와 같습니다.
- CONFIRMED: 팀 확정
- PROPOSED: 제안 (합의 전, 바뀔 수 있음)
값을 바꾸면 contracts.md와 docs/db-schema.md를 같은 PR에서 갱신합니다.
"""

from enum import StrEnum


class ActionItemStatus(StrEnum):
    """contracts §4.1 — PROPOSED"""

    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    ASSIGNED = "ASSIGNED"
    COLLECTING = "COLLECTING"
    SUBMITTED = "SUBMITTED"
    QA_REVIEW = "QA_REVIEW"
    AUDIT_READY = "AUDIT_READY"


class Role(StrEnum):
    """contracts §1 역할 값 — CONFIRMED (2026-11-06, P9) + ADMIN (2026-11-06, 인원 등록표 제안)"""

    SCRIBE = "SCRIBE"
    BACK_ROOM_LEAD = "BACK_ROOM_LEAD"
    ASSIGNEE = "ASSIGNEE"
    REVIEWER = "REVIEWER"
    QA = "QA"
    SCHEDULER = "SCHEDULER"
    QA_HEAD = "QA_HEAD"
    ADMIN = "ADMIN"


class FrontRoomResult(StrEnum):
    """contracts §5-H Front Room 결과 — CONFIRMED (2026-11-06, P8; 2026-11-14 AUDITED 추가). Action Item 상태가 아닙니다."""

    IN_FRONT_ROOM = "IN_FRONT_ROOM"  # 대응 중 (예전 값 — 화면은 더 쓰지 않음, 기존 행 호환용)
    AUDITED = "AUDITED"  # 감사 완료 (Pass/Fail은 Post-Audit에서 정함, 2026-11-14)
    PASS = "PASS"
    FAIL = "FAIL"


class FailSeverity(StrEnum):
    """contracts §5-H Fail 구분 (2026-11-14 팀 확인). result가 FAIL일 때만, 없으면 아직 검토 중"""

    MAJOR = "MAJOR"
    MINOR = "MINOR"


class ScheduleSlotKind(StrEnum):
    """contracts §3.4 일정 칸 종류 (#90 합의)"""

    ACTION_ITEM = "ACTION_ITEM"  # Action Item 리뷰
    FIXED = "FIXED"  # 감사관 고정 일정 (투어·인터뷰)
    BREAK = "BREAK"


class ScheduleSlotStatus(StrEnum):
    """contracts §3.4 — 확정 후 변경은 취소(사유) 후 새로 배치"""

    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class ActionItemSource(StrEnum):
    """contracts §3.1"""

    LLM = "LLM"
    MANUAL = "MANUAL"


class RuleErrorCode(StrEnum):
    """contracts §4.2 — 목록 CONFIRMED"""

    DOC_MISSING = "DOC_MISSING"
    WRONG_VERSION = "WRONG_VERSION"
    SCOPE_MISMATCH = "SCOPE_MISMATCH"
    UNAPPROVED = "UNAPPROVED"
    RESTRICTED = "RESTRICTED"
    POTENTIAL_GAP = "POTENTIAL_GAP"
    OTHER = "OTHER"  # 사람이 만드는 티켓 (contracts §4.3). Rule Engine은 내지 않음


class TicketCreatedStage(StrEnum):
    """OTHER 티켓을 만든 단계 (contracts §4.3). 2026-11-09 ASSIGNEE·REVIEWER, 2026-11-13 QA 추가 (QA Fail)"""

    ASSIGNEE = "ASSIGNEE"  # 담당자 단계 (제출 전)
    REVIEWER = "REVIEWER"  # 책임자 검토 단계 (QA_REVIEW)
    QA = "QA"  # QA 검토 단계 (AUDIT_READY, QA 승인 전) — 2026-11-13 QA Fail


class Severity(StrEnum):
    """contracts §4.2 — PROPOSED"""

    BLOCKING = "BLOCKING"
    WARNING = "WARNING"


class ErrorTicketStatus(StrEnum):
    """contracts §4.3 — 목록 CONFIRMED"""

    OPEN = "OPEN"
    ASSIGNED = "ASSIGNED"
    FIX_IN_PROGRESS = "FIX_IN_PROGRESS"
    RECHECK = "RECHECK"
    RESOLVED = "RESOLVED"
    REJECTED = "REJECTED"


class ReleaseApprovalStatus(StrEnum):
    """contracts §3.2"""

    ACTIVE = "ACTIVE"
    REVOKED = "REVOKED"


class AuditSessionStatus(StrEnum):
    """값 목록은 contracts에 없음 — PROPOSED (세션 시작 방식 TBD)"""

    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class EvidenceSelectionStatus(StrEnum):
    """contracts §8 '선택 상태' — 값 PROPOSED"""

    SELECTED = "SELECTED"
    EXCLUDED = "EXCLUDED"
    SUBMITTED = "SUBMITTED"


class DocumentApprovalStatus(StrEnum):
    """사내 문서관리 기준의 발효 상태 (Rule Engine UNAPPROVED 판단용). 외부 공개 승인과 다름.

    더미 메타데이터 '승인상태' 값에서 옮김 — PROPOSED
    """

    APPROVED = "APPROVED"  # 승인
    IN_REVIEW = "IN_REVIEW"  # 검토중
    DRAFT = "DRAFT"  # 초안
    UNAPPROVED = "UNAPPROVED"  # 미승인


class DisclosureClass(StrEnum):
    """문서 접근·공개 등급. contracts §9 '문서 접근 등급 값 형식' TBD → PROPOSED

    더미 메타데이터 '공개 구분' 값에서 옮김
    """

    AUDIT_DISCLOSABLE = "AUDIT_DISCLOSABLE"  # 내부·감사 공개 가능
    RESTRICTED = "RESTRICTED"  # 제한 공개
    INTERNAL_ONLY = "INTERNAL_ONLY"  # 내부 참고 전용
