"""front room results: 결과 AUDITED(감사 완료) 추가 + Fail 구분 fail_severity (contracts §5-H, 2026-11-14 팀 확인)

- result 허용 값 CHECK에 'AUDITED' 추가 (값이 늘어나기만 하므로 기존 행은 그대로)
- fail_severity 칸 추가: 'MAJOR' · 'MINOR' 또는 NULL. FAIL일 때만 값을 가질 수 있음 (FAIL인데 NULL = 검토 중)
- append-only 트리거는 그대로 (칸 추가는 UPDATE가 아니므로 트리거와 무관)
작성: 유수환 (2026-11-14). 마이그레이션 담당 신예림 님께 PR 코멘트로 공유.

Revision ID: 5e2b9d7c1a40
Revises: c4e8a1f2d907
Create Date: 2026-11-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '5e2b9d7c1a40'
down_revision: Union[str, None] = 'c4e8a1f2d907'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(op.f('ck_front_room_results_result_allowed'), 'front_room_results', type_='check')
    op.create_check_constraint(op.f('ck_front_room_results_result_allowed'), 'front_room_results',
                               "result IN ('IN_FRONT_ROOM', 'AUDITED', 'PASS', 'FAIL')")
    op.add_column('front_room_results', sa.Column('fail_severity', sa.String(length=8), nullable=True))
    op.create_check_constraint(op.f('ck_front_room_results_fail_severity_allowed'), 'front_room_results',
                               "fail_severity IN ('MAJOR', 'MINOR')")
    op.create_check_constraint(op.f('ck_front_room_results_fail_severity_only_fail'), 'front_room_results',
                               "fail_severity IS NULL OR result = 'FAIL'")


def downgrade() -> None:
    # 이력은 append-only라 AUDITED 행을 고칠 수 없습니다. 예전 CHECK는 NOT VALID로 다시 걸어
    # 이미 있는 행은 그대로 두고 새 기록에만 적용합니다 (Fail 구분 칸은 지움).
    op.drop_constraint(op.f('ck_front_room_results_fail_severity_only_fail'), 'front_room_results', type_='check')
    op.drop_constraint(op.f('ck_front_room_results_fail_severity_allowed'), 'front_room_results', type_='check')
    op.drop_column('front_room_results', 'fail_severity')
    op.drop_constraint(op.f('ck_front_room_results_result_allowed'), 'front_room_results', type_='check')
    op.execute(
        "ALTER TABLE front_room_results ADD CONSTRAINT ck_front_room_results_result_allowed "
        "CHECK (result IN ('IN_FRONT_ROOM', 'PASS', 'FAIL')) NOT VALID"
    )
