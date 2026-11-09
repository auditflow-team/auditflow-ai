// 읽기 전용 Action Item 카드 (Command Center, Back Room, Front Room의 확인 완료 항목)
import { Badge } from "@/shared/ui/badge";
import { SCOPE_FIELDS, type ActionItem } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { departmentLabel, evidenceLabel } from "@/mocks/masterData.mock";
import { ActionStatusBadge } from "./ActionStatusBadge";

export function ActionItemCard({ item, selected, onClick }: { item: ActionItem; selected?: boolean; onClick?: () => void }) {
  return (
    <div onClick={onClick} className={cn("rounded-lg border border-line bg-surface p-3", onClick && "cursor-pointer hover:bg-canvas", selected && "border-navy bg-navy-soft/40")}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-baseline gap-1.5">
            {item.display_no && <span className="shrink-0 font-mono text-xs font-semibold text-front">{item.display_no}</span>}
            <span className="truncate text-sm font-semibold">{item.title || "(제목 없음)"}</span>
          </div>
          <div className="mt-1 flex flex-wrap gap-1">
            {item.evidence_type_codes.map((c) => <Badge key={c}>{evidenceLabel(c)}</Badge>)}
            {item.department_codes.map((c) => <Badge key={c} tone="navy">담당 {departmentLabel(c)}</Badge>)}
          </div>
        </div>
        <ActionStatusBadge status={item.status} />
      </div>
      <ScopeLine item={item} />
      {item.status === "CONFIRMED" && !item.department_codes.length && (
        <p className="mt-2 text-xs text-bad">매핑 규칙에 없는 증빙 유형이라 부서가 배정되지 않았습니다. (수동 지정 방식 TBD)</p>
      )}
    </div>
  );
}

const SCOPE_SHORT = { product_code: "제품", lot_code: "Lot", change_number: "변경" } as const;

/** 범위 표시: DRAFT의 빈 칸 = 미확인, 확정 이후 빈 칸 = 제한 없음 (contracts §3.1) */
function ScopeLine({ item }: { item: ActionItem }) {
  const emptyText = item.status === "DRAFT" ? "미확인" : "제한 없음";
  return (
    <div className="mt-1.5 flex flex-wrap gap-x-3 text-[11px] text-muted">
      {SCOPE_FIELDS.map((f) => (
        <span key={f}>
          {SCOPE_SHORT[f]} <span className={item[f] ? "font-medium text-ink" : ""}>{item[f] ?? emptyText}</span>
        </span>
      ))}
    </div>
  );
}
