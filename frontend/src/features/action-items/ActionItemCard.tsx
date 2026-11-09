// Action Item 카드 (Command Center, Back Room, Front Room의 확인 완료 항목)
// Back Room에서는 people·me를 넘겨 담당자·책임자, 경과 시간, "내 담당", 담당자 변경 버튼을 보여 줍니다 (2026-11-09).
import { Clock, User } from "lucide-react";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { SCOPE_FIELDS, type ActionItem, type ActorContext, type Person } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { departmentLabel, evidenceLabel } from "@/mocks/masterData.mock";
import { ActionStatusBadge } from "./ActionStatusBadge";
import { PRE_ASSIGNMENT_STATUSES, elapsedMinutes, formatElapsed, isMine, isOverdue, reassignMode } from "./cardLogic";
import { personName } from "./people";

interface Props {
  item: ActionItem;
  selected?: boolean;
  onClick?: () => void;
  /** 넘기면 담당자·책임자 줄을 보여 줌 */
  people?: readonly Person[];
  /** 넘기면 "내 담당" 배지와 담당자 변경 버튼을 판단 (시연용 역할 전환의 현재 사람) */
  me?: ActorContext;
  /** 경과 시간 기준 시각 (ms). 화면이 1분마다 갱신해 넘김 */
  now?: number;
  onReassign?: () => void;
}

export function ActionItemCard({ item, selected, onClick, people, me, now, onReassign }: Props) {
  const preAssignment = PRE_ASSIGNMENT_STATUSES.has(item.status);
  const mine = me ? isMine(item, me) : false;
  const mode = me && onReassign ? reassignMode(item, me) : null;
  return (
    <div
      onClick={onClick}
      className={cn(
        "rounded-lg border border-line bg-surface p-3",
        onClick && "cursor-pointer hover:bg-canvas",
        selected && "border-navy bg-navy-soft/40",
        me && preAssignment && "opacity-60",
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
      <ScopeLine item={item} />
      {item.status === "CONFIRMED" && !item.department_codes.length && (
        <p className="mt-2 text-xs text-bad">매핑 규칙에 없는 증빙 유형이라 부서가 배정되지 않았습니다. (수동 지정 방식 TBD)</p>
      )}
      {me && preAssignment && <p className="mt-2 text-xs text-muted">Front Room 확인 대기 — 아직 배정 전입니다</p>}
      {people && !preAssignment && <PeopleLine item={item} people={people} now={now ?? Date.now()} />}
      {(mine || mode) && (
        <div className="mt-2 flex items-center justify-between gap-2">
          {mine ? <Badge tone="ok">{me?.role === "BACK_ROOM_LEAD" ? "재배정 필요" : "내 담당"}</Badge> : <span />}
          {mode && (
            <Button
              size="sm"
              variant="outline"
              onClick={(e) => {
                e.stopPropagation(); // 카드 선택과 분리
                onReassign?.();
              }}
            >
              {mode === "SELF" ? "담당자 변경" : "재배정"}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** 담당 · 책임 이름과 경과 시간 (1시간 넘으면 주황색, 사람이 움직여야 하는 상태만) */
function PeopleLine({ item, people, now }: { item: ActionItem; people: readonly Person[]; now: number }) {
  const minutes = elapsedMinutes(item.status_changed_at, now);
  const overdue = isOverdue(item, now);
  const assignee = personName(people, item.assignee_id);
  const reviewer = personName(people, item.reviewer_id);
  return (
    <div className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs">
      <span className="inline-flex items-center gap-1 text-ink">
        <User className="size-3.5 text-muted" aria-hidden />
        {assignee ? <>담당 {assignee}</> : <span className="text-muted">담당 없음</span>}
        {reviewer && <span className="text-muted">· 책임 {reviewer}</span>}
      </span>
      {minutes !== null && (
        <span className={cn("inline-flex items-center gap-1", overdue ? "font-semibold text-amber" : "text-muted")} title={overdue ? "1시간 넘게 이 상태입니다" : undefined}>
          <Clock className="size-3.5" aria-hidden />
          {formatElapsed(minutes)}
          {overdue && <span className="sr-only"> (1시간 초과)</span>}
        </span>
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
