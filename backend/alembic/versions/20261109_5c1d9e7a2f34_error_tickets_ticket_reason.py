"""error tickets: reason → ticket_reason (contracts §4.3, 2026-11-09 최윤지 합의)

티켓을 만든 사유는 ticket_reason, 상태 변경 사유는 reason으로 이름을 나눕니다 (API 응답·Audit Trail payload와 같은 이름).
CHECK ck_error_tickets_other_needs_origin의 식은 PostgreSQL이 컬럼 이름 변경을 따라 자동으로 고칩니다.

Revision ID: 5c1d9e7a2f34
Revises: 3e8a1f6c2b90
Create Date: 2026-11-09 03:06:00.423661
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5c1d9e7a2f34'
down_revision: Union[str, None] = '3e8a1f6c2b90'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('error_tickets', 'reason', new_column_name='ticket_reason')


def downgrade() -> None:
    op.alter_column('error_tickets', 'ticket_reason', new_column_name='reason')
