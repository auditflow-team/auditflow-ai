"""action items: 건별 QA 승인 기록 qa_approved_by · qa_approved_at (2026-11-14, ADR-018 후속 — 유수환 결정, 신예림 작성)

"QA 승인됨"을 문서 공개 승인만으로 추정하지 않고, 그 건에 QA가 직접 승인한 기록으로 정합니다.
같은 문서라도 질문이 다르면 QA가 그 건을 직접 봐야 하기 때문입니다 (다른 건의 QA 승인으로 문서가 공개 승인돼도 이 건은 QA 승인 전).

- 칸 2개 (NULL 허용): qa_approved_by(QA actor_id), qa_approved_at(승인 시각)
- CHECK: 둘은 함께 있거나 함께 없음 / 값은 감사 대기(AUDIT_READY)일 때만 (떠나면 상태 머신이 비움)
- 기존 행 채우기: 지금 AUDIT_READY이고, 지금 상태가 된 뒤(status_changed_at 이후)의 마지막 QA 단계 결정
  (QA_REVIEW_DECIDED, payload.stage = 'QA')이 APPROVED인 건만 그 기록의 actor·시각으로 채웁니다. 나머지는 NULL(추측하지 않음).
  이 규칙으로 못 채운 건은 QA가 다시 승인해야 일정 배치·Front Room 제시가 됩니다.

Revision ID: 9d4f7b2e6c18
Revises: 5e2b9d7c1a40
Create Date: 2026-11-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '9d4f7b2e6c18'
down_revision: Union[str, None] = '5e2b9d7c1a40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('action_items', sa.Column('qa_approved_by', sa.String(length=64), nullable=True))
    op.add_column('action_items', sa.Column('qa_approved_at', sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE action_items ai
           SET qa_approved_by = e.actor_id, qa_approved_at = e.occurred_at
          FROM (
                SELECT DISTINCT ON (entity_id) entity_id, actor_id, occurred_at, payload->>'decision' AS decision
                  FROM audit_events
                 WHERE event_type = 'QA_REVIEW_DECIDED' AND entity_type = 'action_item' AND payload->>'stage' = 'QA'
                 ORDER BY entity_id, occurred_at DESC, id DESC
               ) e
         WHERE e.entity_id = ai.id::text
           AND ai.status = 'AUDIT_READY'
           AND e.decision = 'APPROVED'
           AND e.occurred_at >= ai.status_changed_at
        """
    )
    op.create_check_constraint(op.f('ck_action_items_qa_approval_both_or_none'), 'action_items',
                               "(qa_approved_by IS NULL) = (qa_approved_at IS NULL)")
    op.create_check_constraint(op.f('ck_action_items_qa_approval_only_audit_ready'), 'action_items',
                               "qa_approved_at IS NULL OR status = 'AUDIT_READY'")


def downgrade() -> None:
    # 되돌리면 건별 기록이 사라지고, QA 승인 여부는 예전처럼 문서 공개 승인으로만 추정됩니다 (Audit Trail 기록은 그대로)
    op.drop_constraint(op.f('ck_action_items_qa_approval_only_audit_ready'), 'action_items', type_='check')
    op.drop_constraint(op.f('ck_action_items_qa_approval_both_or_none'), 'action_items', type_='check')
    op.drop_column('action_items', 'qa_approved_at')
    op.drop_column('action_items', 'qa_approved_by')
