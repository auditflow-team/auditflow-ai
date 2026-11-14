"""error tickets: created_stage에 QA 추가 (QA Fail, 2026-11-13)

QA 검토 단계에서 QA가 Fail(반려)하면 사람이 만드는 OTHER 티켓을 created_stage='QA'로 남깁니다.
허용 값 CHECK 하나만 다시 만듭니다 (값이 늘어나기만 하므로 기존 행은 그대로).

Revision ID: c4e8a1f2d907
Revises: 61f1299135a9
Create Date: 2026-11-13
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'c4e8a1f2d907'
down_revision: Union[str, None] = '61f1299135a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(op.f('ck_error_tickets_created_stage_allowed'), 'error_tickets', type_='check')
    op.create_check_constraint(op.f('ck_error_tickets_created_stage_allowed'), 'error_tickets',
                               "created_stage IN ('ASSIGNEE', 'REVIEWER', 'QA')")


def downgrade() -> None:
    # 되돌리면 QA 단계 티켓은 가장 가까운 사람 검토 단계(REVIEWER)로 바꿉니다 (생성 사유·만든 사람은 그대로)
    op.execute("UPDATE error_tickets SET created_stage = 'REVIEWER' WHERE created_stage = 'QA'")
    op.drop_constraint(op.f('ck_error_tickets_created_stage_allowed'), 'error_tickets', type_='check')
    op.create_check_constraint(op.f('ck_error_tickets_created_stage_allowed'), 'error_tickets',
                               "created_stage IN ('ASSIGNEE', 'REVIEWER')")
