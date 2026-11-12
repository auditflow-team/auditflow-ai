"""action items: request_text TEXT NULL (contracts §3.1, PROPOSED)

[초안 — 신예림 검토 전] CLAUDE.md §13에 따라 마이그레이션은 신예림 담당입니다. 이 파일은 STEP 5 검토용 초안이며
병합 전에 신예림님이 확인·수정·재생성합니다.

- 추출 v3가 만든 "원래 의도와 공통 맥락을 보존한 독립 요청 문장"을 저장합니다 (자동 검색 입력).
- 기존 행은 NULL로 둡니다 (값을 추측해 채우지 않음). NULL이면 자동 검색 API가 422가 아니라 409(REQUEST_TEXT_MISSING)로 막습니다.

Revision ID: 61f1299135a9
Revises: 8a3f2c6d1e57
Create Date: 2026-11-12 05:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '61f1299135a9'
down_revision: Union[str, None] = '8a3f2c6d1e57'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('action_items', sa.Column('request_text', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('action_items', 'request_text')
