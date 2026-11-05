import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import type { ActionItem } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { ActionStatusBadge } from "./ActionStatusBadge";

/** DRAFT(LLM 추출 직후)는 사용자가 확인해야 다음 단계로 감 (contracts §0-4) */
export function ActionItemCard({ item, selected, onClick }: { item: ActionItem; selected?: boolean; onClick?: () => void }) {
  return (
    <div onClick={onClick} className={cn("rounded-lg border border-line p-3", onClick && "cursor-pointer hover:bg-canvas", selected && "border-navy bg-navy-soft/40")}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold">{item.title}</div>
          <div className="mt-0.5 text-xs text-muted">
            {item.department_codes.length ? item.department_codes.join(", ") : "부서 미배정"} · {item.evidence_type_codes.join(", ")}
          </div>
        </div>
        <ActionStatusBadge status={item.status} />
      </div>
      {item.status === "DRAFT" && (
        <div className="mt-2 flex items-center justify-between">
          <Badge tone="amber">{item.source === "LLM" ? "AI 추출 · 확인 필요" : "확인 필요"}</Badge>
          <div className="flex gap-1">
            {/* TODO: Action Item 수정·확인 API 연결 (미구현) */}
            <Button size="sm" variant="ghost" disabled>수정</Button>
            <Button size="sm" variant="outline" disabled>확인</Button>
          </div>
        </div>
      )}
    </div>
  );
}
