"""search tables: document_pages(페이지별 파싱 텍스트)·document_chunks(검색 청크·임베딩) (contracts §8-5)

필드 정의는 검색 담당(최윤지)의 2026-11-05 명세를 따릅니다.

pgvector 확장은 관리자(superuser) 권한이 있어야 설치됩니다. 앱 DB 계정은 관리자가 아니므로,
DB를 준비할 때 관리자가 `CREATE EXTENSION vector`를 한 번 실행해 둡니다 (Docker 초기화 스크립트 등).
이 마이그레이션은 설치돼 있으면 그냥 지나가고, 없으면 "Must be superuser" 오류로 멈춥니다.
downgrade는 확장을 지우지 않습니다 (관리자가 설치한 것이고, 지우려면 관리자 권한이 필요함).

Revision ID: 97a03e298c19
Revises: d78f243e13c1
Create Date: 2026-11-05 07:05:41.190786
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.types import UserDefinedType


class _Vector(UserDefinedType):
    """이 마이그레이션 시점의 VECTOR(n) 정의 (앱 코드가 바뀌어도 마이그레이션이 그대로 돌도록 따로 둠)."""

    cache_ok = True

    def __init__(self, dim: int):
        self.dim = dim

    def get_col_spec(self, **kw) -> str:
        return f"VECTOR({self.dim})"


revision: str = '97a03e298c19'
down_revision: Union[str, None] = 'd78f243e13c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table('document_chunks',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('document_sha256', sa.String(length=64), nullable=False),
    sa.Column('chunk_index', sa.Integer(), nullable=False),
    sa.Column('page_start', sa.Integer(), nullable=False),
    sa.Column('page_end', sa.Integer(), nullable=False),
    sa.Column('section_path', sa.Text(), nullable=True),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('index_text', sa.Text(), nullable=False),
    sa.Column('embedding', _Vector(1024), nullable=False),
    sa.Column('embedding_model', sa.String(length=128), nullable=False),
    sa.Column('chunker_version', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('page_start >= 1 AND page_end >= page_start', name=op.f('ck_document_chunks_page_range_valid')),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], name=op.f('fk_document_chunks_document_id_documents')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_document_chunks')),
    sa.UniqueConstraint('document_id', 'document_sha256', 'chunk_index', name='uq_document_chunks_doc_chunk')
    )
    op.create_index('ix_document_chunks_document_id_sha256', 'document_chunks', ['document_id', 'document_sha256'], unique=False)
    op.create_table('document_pages',
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('document_sha256', sa.String(length=64), nullable=False),
    sa.Column('page', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('parser_version', sa.String(length=32), nullable=False),
    sa.Column('parsed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('page >= 1', name=op.f('ck_document_pages_page_positive')),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], name=op.f('fk_document_pages_document_id_documents')),
    sa.PrimaryKeyConstraint('document_id', 'document_sha256', 'page', name=op.f('pk_document_pages'))
    )


def downgrade() -> None:
    op.drop_table('document_pages')
    op.drop_index('ix_document_chunks_document_id_sha256', table_name='document_chunks')
    op.drop_table('document_chunks')
