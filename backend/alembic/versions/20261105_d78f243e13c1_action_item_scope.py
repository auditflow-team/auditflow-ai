"""action item scope: action_items에 검증·검색 범위 컬럼 3개 추가 (contracts §3.1)

값이 없는 기존 행은 NULL(DRAFT=미확인, CONFIRMED 이후=제한 없음)이 됩니다.

Revision ID: d78f243e13c1
Revises: 26b6dfa3db3a
Create Date: 2026-11-05 06:07:22.270647
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd78f243e13c1'
down_revision: Union[str, None] = '26b6dfa3db3a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('action_items', sa.Column('product_code', sa.String(length=32), nullable=True))
    op.add_column('action_items', sa.Column('lot_code', sa.String(length=32), nullable=True))
    op.add_column('action_items', sa.Column('change_number', sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column('action_items', 'change_number')
    op.drop_column('action_items', 'lot_code')
    op.drop_column('action_items', 'product_code')
