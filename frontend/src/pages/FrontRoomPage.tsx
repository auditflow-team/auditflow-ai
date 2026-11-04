// Front Room — 감사 요청 접수 (ADR-007 2~3단계, 담당: 유수환)
import { Card, CardHeader } from "@/shared/ui/card";
import { ChatPanel } from "@/features/front-room/ChatPanel";
import { ActionItemCard } from "@/features/action-items/ActionItemCard";
import { useActionItems } from "@/features/action-items/useActionItems";
import { MOCK_MESSAGES, MOCK_SESSION } from "@/mocks";

export function FrontRoomPage() {
  const { data: items = [], isLoading } = useActionItems(MOCK_SESSION.audit_session_id);

  return (
    <div className="grid h-full grid-cols-[1.3fr_1fr] gap-4">
      <ChatPanel messages={MOCK_MESSAGES} />
      <Card className="min-h-0 overflow-auto">
        <CardHeader title="추출된 Action Item" extra={<span className="text-xs text-muted">확인해야 부서 매핑으로 넘어감</span>} />
        <div className="space-y-2 p-4">
          {isLoading ? <p className="text-sm text-muted">불러오는 중…</p> : items.map((i) => <ActionItemCard key={i.id} item={i} />)}
        </div>
      </Card>
    </div>
  );
}
