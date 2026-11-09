"""error tickets OTHER: 사람이 만드는 티켓 (contracts §4.3, #90)

- error_code 허용 값에 OTHER 추가 (Rule Engine은 내지 않음, 사람이 반려·지적할 때만)
- created_stage(ASSIGNEE/REVIEWER) · created_by(actor_id) · reason(사유 원문) 칸 추가
- OTHER만 created_stage를 가지며, OTHER면 created_by·reason 필수이고 심각도는 BLOCKING
  (2026-11-09 유수환 합의로 만드는 단계는 ASSIGNEE·REVIEWER 두 개. QA 단계는 없음)

Revision ID: 3e8a1f6c2b90
Revises: 0dfd5f8b58fd
Create Date: 2026-11-09 01:46:35.453242
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '3e8a1f6c2b90'
down_revision: Union[str, None] = '0dfd5f8b58fd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_CODES = "'DOC_MISSING', 'WRONG_VERSION', 'SCOPE_MISMATCH', 'UNAPPROVED', 'RESTRICTED', 'POTENTIAL_GAP'"


def upgrade() -> None:
    op.add_column('error_tickets', sa.Column('created_stage', sa.String(length=16), nullable=True))
    op.add_column('error_tickets', sa.Column('created_by', sa.String(length=64), nullable=True))
    op.add_column('error_tickets', sa.Column('reason', sa.Text(), nullable=True))
    # autogenerate는 기존 테이블의 CHECK 변경을 잡지 못해 직접 씀
    op.drop_constraint(op.f('ck_error_tickets_error_code_allowed'), 'error_tickets', type_='check')
    op.create_check_constraint(op.f('ck_error_tickets_error_code_allowed'), 'error_tickets',
                               f"error_code IN ({OLD_CODES}, 'OTHER')")
    op.create_check_constraint(op.f('ck_error_tickets_created_stage_allowed'), 'error_tickets',
                               "created_stage IN ('ASSIGNEE', 'REVIEWER')")
    op.create_check_constraint(op.f('ck_error_tickets_created_stage_only_for_other'), 'error_tickets',
                               "(error_code = 'OTHER') = (created_stage IS NOT NULL)")
    op.create_check_constraint(
        op.f('ck_error_tickets_other_needs_origin'), 'error_tickets',
        "error_code <> 'OTHER' OR (created_by IS NOT NULL AND btrim(created_by) <> '' AND reason IS NOT NULL"
        " AND btrim(reason) <> '' AND severity = 'BLOCKING')",
    )


def downgrade() -> None:
    # 되돌리면 OTHER라는 코드와 사유 칸이 없어지므로 OTHER 티켓 행도 지웁니다 (개발 DB용).
    # 만든 단계·사람·사유는 Audit Trail의 ERROR_TICKET_CREATED 기록에 남아 있습니다.
    op.execute("DELETE FROM error_tickets WHERE error_code = 'OTHER'")
    op.drop_constraint(op.f('ck_error_tickets_other_needs_origin'), 'error_tickets', type_='check')
    op.drop_constraint(op.f('ck_error_tickets_created_stage_only_for_other'), 'error_tickets', type_='check')
    op.drop_constraint(op.f('ck_error_tickets_created_stage_allowed'), 'error_tickets', type_='check')
    op.drop_constraint(op.f('ck_error_tickets_error_code_allowed'), 'error_tickets', type_='check')
    op.create_check_constraint(op.f('ck_error_tickets_error_code_allowed'), 'error_tickets', f"error_code IN ({OLD_CODES})")
    op.drop_column('error_tickets', 'reason')
    op.drop_column('error_tickets', 'created_by')
    op.drop_column('error_tickets', 'created_stage')
