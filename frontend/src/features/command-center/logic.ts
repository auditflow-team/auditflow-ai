// Command Center 판단 규칙 (담당: 유수환, 2026-11-09 결정). 화면과 분리해 테스트합니다.
import { PIPELINE_STAGES, stageOf, type Stage } from "@/features/action-items/stage";
// 응답 지연 기준은 Back Room 카드와 같은 cardLogic.isOverdue(1시간 초과)를 그대로 씁니다.
import type { ActionItem, ActionItemStatus } from "@/shared/contracts";
import { isOverdue } from "@/features/action-items/cardLogic";

/** Error Ticket에서 쓰는 칸만 (예림님 Ticket 타입과 호환) */
export interface TicketLite {
  action_item_id: string;
  severity: "BLOCKING" | "WARNING" | string;
  status: string;
}

export interface TicketCount {
  blocking: number;
  warning: number;
}

const CLOSED_TICKET = new Set(["RESOLVED", "REJECTED"]);

/** Action Item별 열린 Error 수. BLOCKING(막힘: 검토로 못 넘어감)과 WARNING(경고: 진행은 됨)을 나눠 셈 */
export function countOpenTickets(tickets: readonly TicketLite[]): Map<string, TicketCount> {
  const out = new Map<string, TicketCount>();
  for (const t of tickets) {
    if (CLOSED_TICKET.has(t.status)) continue;
    const c = out.get(t.action_item_id) ?? { blocking: 0, warning: 0 };
    if (t.severity === "BLOCKING") c.blocking += 1;
    else c.warning += 1;
    out.set(t.action_item_id, c);
  }
  return out;
}

export interface Attention {
  reassign: boolean; // 담당자·책임자 비활성 → 재배정 필요
  blocked: boolean; // 열린 BLOCKING Error
  delayed: boolean; // 응답 지연 = 1시간 초과 (Back Room 카드 주황과 같은 기준)
}

export function attentionOf(item: ActionItem, counts: ReadonlyMap<string, TicketCount>, now: number): Attention {
  return {
    reassign: !!item.needs_reassignment,
    blocked: (counts.get(item.id)?.blocking ?? 0) > 0,
    delayed: isOverdue(item, now),
  };
}

export const needsAttention = (a: Attention) => a.reassign || a.blocked || a.delayed;

/** 감사관 코드 = 번호 앞글자 (A-01 → A). 번호가 없으면 null */
export function auditorCodeOf(item: Pick<ActionItem, "display_no">): string | null {
  const m = /^([A-Z])-\d+/.exec(item.display_no ?? "");
  return m ? m[1] : null;
}

/** 상태 7단계별 건수 (0건도 포함, 상태 순서대로) */
/** 화면 단계 7칸별 건수 (2026-11-14, Back Room과 같은 단계 이름 — stage.ts). Pass·Fail 건은 Front Room 결과 줄에서 셈 */
export function stageCounts(
  items: readonly Pick<ActionItem, "id" | "status" | "qa_approved" | "scheduled">[],
  fixing: ReadonlySet<string> = new Set(),
  lastResult: ReadonlyMap<string, string> = new Map(),
): { stage: Stage; count: number }[] {
  const stages = items.map((i) => stageOf(i, lastResult.get(i.id), fixing.has(i.id)));
  return PIPELINE_STAGES.map((stage) => ({ stage, count: stages.filter((s) => s === stage).length }));
}

/** 필터 — 감사관 → 담당자 → status → 응답 지연 (2026-11-09 유수환 결정). 빈 값은 거르지 않음 */
export interface Filters {
  auditor: string | null;
  assignee: string | null;
  status: ActionItemStatus | null;
  delayedOnly: boolean;
  /** 요약의 주의 숫자를 눌렀을 때만 쓰는 추가 조건 */
  attention: keyof Attention | null;
}

export const EMPTY_FILTERS: Filters = { auditor: null, assignee: null, status: null, delayedOnly: false, attention: null };

export interface Row {
  item: ActionItem;
  tickets: TicketCount;
  attention: Attention;
}

export function buildRows(items: readonly ActionItem[], tickets: readonly TicketLite[], now: number): Row[] {
  const counts = countOpenTickets(tickets);
  return items.map((item) => ({ item, tickets: counts.get(item.id) ?? { blocking: 0, warning: 0 }, attention: attentionOf(item, counts, now) }));
}

export function filterRows(rows: readonly Row[], f: Filters): Row[] {
  return rows.filter(
    (r) =>
      (!f.auditor || auditorCodeOf(r.item) === f.auditor) &&
      (!f.assignee || r.item.assignee_id === f.assignee) &&
      (!f.status || r.item.status === f.status) &&
      (!f.delayedOnly || r.attention.delayed) &&
      (!f.attention || r.attention[f.attention]),
  );
}

/** 주의가 필요한 건 먼저 (재배정 → 막힘 → 응답 지연), 그다음 번호순 (번호 없으면 뒤) */
export function sortRows(rows: readonly Row[]): Row[] {
  const rank = (a: Attention) => (a.reassign ? 0 : a.blocked ? 1 : a.delayed ? 2 : 3);
  const no = (r: Row) => r.item.display_no ?? "￿";
  return [...rows].sort((a, b) => rank(a.attention) - rank(b.attention) || no(a).localeCompare(no(b), "en", { numeric: true }));
}

export function attentionTotals(rows: readonly Row[]): Record<keyof Attention, number> {
  return {
    reassign: rows.filter((r) => r.attention.reassign).length,
    blocked: rows.filter((r) => r.attention.blocked).length,
    delayed: rows.filter((r) => r.attention.delayed).length,
  };
}
