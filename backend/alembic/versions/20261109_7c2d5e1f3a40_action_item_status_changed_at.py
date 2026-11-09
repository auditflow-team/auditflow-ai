"""action item status_changed_at: 지금 상태로 바뀐 시각 (contracts §3.1, #90 합의)

새 행은 생성 시각(DB 기본값 now()). 이후에는 상태 머신만 갱신합니다.
기존 행은 상태가 언제 바뀌었는지 기록이 없어서 **마지막 수정 시각(updated_at)으로 채웁니다** (근사값).

Revision ID: 7c2d5e1f3a40
Revises: 4b1e0c7a9d21
Create Date: 2026-11-09 09:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '7c2d5e1f3a40'
down_revision: Union[str, None] = '4b1e0c7a9d21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('action_items', sa.Column('status_changed_at', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE action_items SET status_changed_at = updated_at")
    op.alter_column('action_items', 'status_changed_at', nullable=False, server_default=sa.text('now()'))


def downgrade() -> None:
    op.drop_column('action_items', 'status_changed_at')
