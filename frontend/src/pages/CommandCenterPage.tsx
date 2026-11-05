// Command Center — 전체 Action Item 진행 현황 (담당: 유수환)
import { Card, CardHeader } from "@/shared/ui/card";
import { ACTION_ITEM_STATUSES } from "@/shared/contracts";
import { ActionItemCard } from "@/features/action-items/ActionItemCard";
import { ActionStatusBadge } from "@/features/action-items/ActionStatusBadge";
import { useActionItems } from "@/features/action-items/useActionItems";
import { MOCK_SESSION } from "@/mocks";

export function CommandCenterPage() {
  const { data: items = [] } = useActionItems(MOCK_SESSION.audit_session_id);

  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-4">
      {ACTION_ITEM_STATUSES.map((s) => {
        const list = items.filter((i) => i.status === s);
        return (
          <Card key={s}>
            <CardHeader title={`${list.length}건`} extra={<ActionStatusBadge status={s} />} />
            <div className="space-y-2 p-3">
              {list.length ? list.map((i) => <ActionItemCard key={i.id} item={i} />) : <p className="text-xs text-muted">없음</p>}
            </div>
          </Card>
        );
      })}
    </div>
  );
}
