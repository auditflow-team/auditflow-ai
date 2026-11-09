// 읽기 전용 Action Item 카드. Back Room에서만 SLA와 재배정 동작을 활성화합니다.
import { useEffect, useState } from "react";
import { Clock3 } from "lucide-react";
import { Badge } from "@/shared/ui/badge";
import { SCOPE_FIELDS, type ActionItem, type ActionItemStatus, type ActorContext } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { departmentLabel, evidenceLabel } from "@/mocks/masterData.mock";
import { ActionStatusBadge } from "./ActionStatusBadge";
import { ReassignActionItemDialog } from "./ReassignActionItemDialog";
import type { PersonSummary } from "./api";

const SLA_STATUSES: ReadonlySet<ActionItemStatus> = new Set(["ASSIGNED", "COLLECTING", "QA_REVIEW"]);
const SLA_LIMIT_MS = 60 * 60 * 1000;

function elapsedLabel(milliseconds: number): string {
  const minutes = Math.floor(milliseconds / 60_000);
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours}시간 ${String(minutes % 60).padStart(2, "0")}분` : `${minutes}분`;
}

export function ActionItemCard({
  item,
  selected,
  onClick,
  actor,
  showSla = false,
  people = [],
}: {
  item: ActionItem;
  selected?: boolean;
  onClick?: () => void;
  actor?: ActorContext;
  showSla?: boolean;
  people?: PersonSummary[];
}) {
  const [now, setNow] = useState(() => Date.now());
  const [dialogOpen, setDialogOpen] = useState(false);
  const hasSlaClock = showSla && SLA_STATUSES.has(item.status) && !!item.status_changed_at;

  useEffect(() => {
    if (!hasSlaClock) return;
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, [hasSlaClock]);

  const elapsedMs = item.status_changed_at ? now - Date.parse(item.status_changed_at) : Number.NaN;
  const overdue = hasSlaClock && Number.isFinite(elapsedMs) && elapsedMs > SLA_LIMIT_MS;
  const assignee = people.find((person) => person.person_id === item.assignee_id);
  const reviewer = people.find((person) => person.person_id === item.reviewer_id);
  const canReassign =
    !!actor &&
    (item.status === "ASSIGNED" || item.status === "COLLECTING") &&
    ((actor.role === "ASSIGNEE" && actor.actor_id === item.assignee_id) ||
      (actor.role === "BACK_ROOM_LEAD" && item.needs_reassignment === true));

  return (
    <>
      <div
        onClick={onClick}
        className={cn(
          "rounded-lg border border-line bg-surface p-3",
          onClick && "cursor-pointer hover:bg-canvas",
          selected && "border-navy bg-navy-soft/40",
          overdue && "border-amber bg-amber-soft/40 ring-1 ring-amber/40",
        )}
      >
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
        {item.assignee_id && (
          <p className="mt-1.5 text-[11px] text-muted">
            담당 {assignee?.name ?? item.assignee_id}{assignee?.active === false ? " · 비활성" : ""}
            {item.reviewer_id && <> · 책임자 {reviewer?.name ?? item.reviewer_id}{reviewer?.active === false ? " · 비활성" : ""}</>}
          </p>
        )}
        <ScopeLine item={item} />
        {item.status === "CONFIRMED" && !item.department_codes.length && (
          <p className="mt-2 text-xs text-bad">매핑 규칙에 없는 증빙 유형이라 부서가 배정되지 않았습니다. (수동 지정 방식 TBD)</p>
        )}
        {hasSlaClock && Number.isFinite(elapsedMs) && elapsedMs >= 0 && (
          <div className={cn("mt-2 flex items-center gap-1 text-xs", overdue ? "font-semibold text-amber" : "text-muted")} aria-live="polite">
            <Clock3 className="size-3.5" aria-hidden />
            <span>{overdue ? "1시간 초과 · " : "경과 "}{elapsedLabel(elapsedMs)}</span>
          </div>
        )}
        {canReassign && (
          <div className="mt-3 flex justify-end">
            <button
              type="button"
              onClick={(event) => { event.stopPropagation(); setDialogOpen(true); }}
              className="rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs font-medium text-navy hover:bg-canvas"
            >
              {actor.role === "BACK_ROOM_LEAD" ? "비활성 인원 재배정" : "담당자 변경"}
            </button>
          </div>
        )}
      </div>
      {dialogOpen && actor && <ReassignActionItemDialog item={item} actor={actor} onClose={() => setDialogOpen(false)} />}
    </>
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
