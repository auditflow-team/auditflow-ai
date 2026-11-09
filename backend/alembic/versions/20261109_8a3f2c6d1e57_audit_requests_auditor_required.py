"""audit requests: auditor_id NOT NULL (contracts §3.1 순서 ③, #90)

감사 요청은 요청한 감사관이 필수입니다. ① API 필수 검사(유수환 #103) ② 테스트 정리 ③ NOT NULL(이 마이그레이션).
감사관이 없는 행이 있으면 멈춥니다 (감사관을 추측해 채우지 않습니다).

Revision ID: 8a3f2c6d1e57
Revises: 5c1d9e7a2f34
Create Date: 2026-11-09 03:24:18.764874
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8a3f2c6d1e57'
down_revision: Union[str, None] = '5c1d9e7a2f34'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    missing = op.get_bind().execute(sa.text("SELECT count(*) FROM audit_requests WHERE auditor_id IS NULL")).scalar()
    if missing:
        raise RuntimeError(
            f"요청한 감사관(auditor_id)이 없는 감사 요청이 {missing}건 있어 NOT NULL로 바꿀 수 없습니다. "
            "감사관을 지정하거나 개발 DB를 다시 만든 뒤 실행하세요 (감사관을 추측해 채우지 않습니다)."
        )
    op.alter_column('audit_requests', 'auditor_id',
               existing_type=sa.UUID(),
               nullable=False)


def downgrade() -> None:
    op.alter_column('audit_requests', 'auditor_id',
               existing_type=sa.UUID(),
               nullable=True)
