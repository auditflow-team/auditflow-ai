"""assigned requires assignee: ASSIGNED부터 담당자·책임자 필수 CHECK (contracts §3.1)

배정 로직(유수환 #81)이 assignee_id·reviewer_id를 채우게 된 뒤 추가합니다 (people 마이그레이션 21110842795e에서 미룬 제약).
기존 행 중 위반하는 행(ASSIGNED 이후인데 담당자·책임자가 비어 있음)이 있으면 **멈춥니다.**
담당자를 추측해 채우지 않습니다 (fail-closed). 그 행을 재배정하거나 개발 DB를 다시 만든 뒤 실행하세요.

Revision ID: 4b1e0c7a9d21
Revises: cb0941825acc
Create Date: 2026-11-06 08:10:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '4b1e0c7a9d21'
down_revision: Union[str, None] = 'cb0941825acc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONDITION = "status IN ('DRAFT', 'CONFIRMED') OR (assignee_id IS NOT NULL AND reviewer_id IS NOT NULL)"


def upgrade() -> None:
    bad = op.get_bind().execute(sa.text(f"SELECT count(*) FROM action_items WHERE NOT ({CONDITION})")).scalar()
    if bad:
        raise RuntimeError(
            f"ASSIGNED 이후인데 담당자·책임자가 비어 있는 Action Item이 {bad}건 있어 제약을 추가할 수 없습니다. "
            "재배정하거나 개발 DB를 다시 만든 뒤 실행하세요 (담당자를 추측해 채우지 않습니다)."
        )
    op.create_check_constraint(op.f('ck_action_items_assignee_required_after_confirm'), 'action_items', CONDITION)


def downgrade() -> None:
    op.drop_constraint(op.f('ck_action_items_assignee_required_after_confirm'), 'action_items', type_='check')
