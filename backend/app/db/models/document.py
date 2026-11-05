"""문서 (문서 버전 1건 = 행 1개 = DocRef 1개)."""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_check
from app.db.enums import DisclosureClass, DocumentApprovalStatus
from app.db.models._common import created_at, updated_at


class Document(Base):
    """contracts §8 Document: DocRef 3필드(document_id·version·sha256), title, 접근 등급.

    평가용 정답 라벨(규칙 검증 기대값, 의도된 오류 유형, 정답셋 구분 등)은 여기에 저장하지 않습니다.
    Rule Engine이 정답을 보고 판정하는 일을 막기 위해서입니다.
    """

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("document_number", "version", name="uq_documents_number_version"),
        enum_check("approval_status", DocumentApprovalStatus),
        enum_check("disclosure_class", DisclosureClass),
    )

    # DocRef.document_id — 문서 '버전' 식별자 (contracts §1)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    # 더미 레코드 키 (예: DOC-001). 사람이 읽는 키이며 시드 재실행 시 같은 행을 찾는 데 씀
    doc_key: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    # 문서관리 시스템 번호 (예: SOP-QA-021). 같은 번호에 여러 버전이 있을 수 있음
    document_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    # 파일 바이트의 SHA-256 hex. 파일이 아직 없는 문서는 NULL → 증빙 선택·공개 승인 불가
    sha256: Mapped[str | None] = mapped_column(String(64))
    file_name: Mapped[str | None] = mapped_column(String(255))

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)  # 원문 문서유형 (xlsx)
    # 증빙 유형 코드 (마스터 데이터 12개 중 하나, app.master_data.evidence_code_for로 채움 — 유수환 요청 2026-11-05).
    # NULL 허용: 칸을 나열해 INSERT하는 기존 코드·테스트가 깨지지 않게. 값 목록은 마스터 데이터가 관리하므로 CHECK는 두지 않음
    evidence_type_code: Mapped[str | None] = mapped_column(String(64))
    approval_status: Mapped[str] = mapped_column(String(16), nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)  # NULL = 종료일 미기재
    # NULL = 특정 제품·Lot·변경에 한정되지 않음 (원문 '공통' / '해당 없음')
    product_code: Mapped[str | None] = mapped_column(String(32))
    lot_code: Mapped[str | None] = mapped_column(String(32))
    change_number: Mapped[str | None] = mapped_column(String(32))
    owner_department: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_role: Mapped[str | None] = mapped_column(String(64))
    disclosure_class: Mapped[str] = mapped_column(String(32), nullable=False)
    # 원본 메타데이터 (한글 원문, 정답 라벨 제외). 추적용
    raw_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()
