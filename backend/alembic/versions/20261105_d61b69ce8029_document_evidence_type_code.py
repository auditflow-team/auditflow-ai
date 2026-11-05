"""document evidence type code: documents.evidence_type_code 추가 (마스터 데이터 증빙 유형 코드, 유수환 요청)

NULL 허용입니다. 값은 seed_documents가 app.master_data.evidence_code_for로 채웁니다.

Revision ID: d61b69ce8029
Revises: 97a03e298c19
Create Date: 2026-11-05 07:51:58.043149
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd61b69ce8029'
down_revision: Union[str, None] = '97a03e298c19'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('documents', sa.Column('evidence_type_code', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('documents', 'evidence_type_code')
