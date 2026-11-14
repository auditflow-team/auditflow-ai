// 감사 요청별 Action Item 확인 패널
import { Plus } from "lucide-react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import type { ActionItem } from "@/shared/contracts";
import { MOCK_SESSION } from "@/mocks";
import { ActionItemCard } from "@/features/action-items/ActionItemCard";
import { useActionItems, useAddManualActionItem } from "@/features/action-items/hooks";
import { useMessages } from "./hooks";
import { ActionItemDraftEditor } from "./ActionItemDraftEditor";

export function ActionItemReview() {
  const { data: items = [], isLoading } = useActionItems(MOCK_SESSION.audit_session_id);
  const { data: messages = [] } = useMessages();
  const addManual = useAddManualActionItem();

  // 요청(메시지) 최신순으로 묶기
  const requests = messages.filter((m) => m.audit_request_id).reverse();
  const byRequest = (id: string) => items.filter((i) => i.audit_request_id === id);
  const draftCount = items.filter((i) => i.status === "DRAFT").length;

  return (
    <Card className="flex h-full min-h-0 flex-col">
      <CardHeader title="Action Item 확인" extra={draftCount ? <Badge tone="amber">확인 대기 {draftCount}건</Badge> : <Badge tone="ok">모두 확인됨</Badge>} />
      <div className="flex-1 space-y-5 overflow-auto p-4">
        {isLoading && <p className="text-sm text-muted">불러오는 중…</p>}
        {!isLoading && !requests.length && <p className="text-sm text-muted">왼쪽 대화에서 감사 요청을 등록하면 여기에 Action Item이 나타납니다.</p>}
        {requests.map((m) => {
          const list = byRequest(m.audit_request_id!);
          return (
            <section key={m.id}>
              <div className="mb-2 border-l-2 border-navy pl-2">
                <div className="text-xs text-muted">요청 원문</div>
                <p className="line-clamp-2 text-sm">{m.text}</p>
              </div>
              <div className="space-y-2">
                {list.length === 0 && (
                  <p className="rounded-lg border border-dashed border-line p-3 text-xs text-muted">자동으로 만든 Action Item이 없습니다 — 추출에 실패했거나(예: OpenAI 키 미설정) 문서·자료 요청을 찾지 못했습니다. 아래 [직접 추가]로 만드세요.</p>
                )}
                {list.map((i: ActionItem) => (i.status === "DRAFT" ? <ActionItemDraftEditor key={i.id} item={i} /> : <ActionItemCard key={i.id} item={i} />))}
                <Button variant="ghost" size="sm" disabled={addManual.isPending} onClick={() => addManual.mutate(m.audit_request_id!)}>
                  <Plus className="size-4" /> 직접 추가
                </Button>
              </div>
            </section>
          );
        })}
      </div>
    </Card>
  );
}
