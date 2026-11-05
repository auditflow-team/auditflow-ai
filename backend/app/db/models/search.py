"""검색용 데이터: 페이지별 파싱 텍스트·검색 청크 (contracts §8-5).

필요한 데이터와 내부 형식은 검색 담당(최윤지)이 정하고, 모델·마이그레이션은 신예림이 만듭니다.
필드 정의: 2026-11-05 최윤지 명세.

- 어느 파일을 파싱했는지 알 수 있도록 실제 파싱한 PDF의 SHA-256을 함께 저장합니다.
  documents.sha256이 바뀌면(파일 교체) 예전 해시의 행은 그 문서 버전의 텍스트가 아닙니다.
- 범위(제품·Lot·변경)는 documents에서 조인해 쓰고 여기에 중복 저장하지 않습니다.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, uuid_pk
from app.db.types import Vector

# BAAI/bge-m3 dense 출력 차원. 공식 모델 카드로 확인(최윤지, 2026-11-05). 실행 시 차원 검증은 검색 코드에서 추가 예정
EMBEDDING_DIM = 1024


class DocumentPage(Base):
    """페이지별 원문 추출 텍스트. Context Checker가 읽습니다 (get_document_pages)."""

    __tablename__ = "document_pages"
    __table_args__ = (CheckConstraint("page >= 1", name="page_positive"),)

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id"), primary_key=True
    )
    document_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    page: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)  # 원문 추출 텍스트만 (빈 페이지는 "")
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)
    parsed_at: Mapped[datetime] = created_at()


class DocumentChunk(Base):
    """검색 청크와 임베딩."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "document_sha256", "chunk_index", name="uq_document_chunks_doc_chunk"),
        CheckConstraint("page_start >= 1 AND page_end >= page_start", name="page_range_valid"),
        Index("ix_document_chunks_document_id_sha256", "document_id", "document_sha256"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False
    )
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_start: Mapped[int] = mapped_column(Integer, nullable=False)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False)
    section_path: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    index_text: Mapped[str] = mapped_column(Text, nullable=False)  # 색인용 텍스트 (Contextual 문맥 포함 가능)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    chunker_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = created_at()
