// Post-Audit 감사 종료 규칙 (담당: 유수환). 판단은 서버(신예림 close API)가 하고, 화면은 미리 보여 주기만 합니다.
// contracts §3.5: 미완료 = AUDIT_READY가 아닌 Action Item, 또는 열린 Error Ticket. 미완료가 있으면 확인 + 사유가 필요.
import type { ActionItem } from "@/shared/contracts";
import type { TicketLite } from "@/features/command-center/logic";

export interface IncompletePreview {
  items: Pick<ActionItem, "id" | "display_no" | "title" | "status">[];
  openTicketCount: number;
}

const CLOSED_TICKET = new Set(["RESOLVED", "REJECTED"]);

export function incompletePreview(items: readonly ActionItem[], tickets: readonly TicketLite[]): IncompletePreview {
  return {
    items: items
      .filter((i) => i.status !== "AUDIT_READY")
      .map(({ id, display_no, title, status }) => ({ id, display_no, title, status }))
      .sort((a, b) => (a.display_no ?? "￿").localeCompare(b.display_no ?? "￿", "en", { numeric: true })),
    openTicketCount: tickets.filter((t) => !CLOSED_TICKET.has(t.status)).length,
  };
}

export const hasIncomplete = (p: IncompletePreview) => p.items.length > 0 || p.openTicketCount > 0;

export interface CloseBody {
  acknowledge_incomplete: boolean;
  reason: string | null;
}

/** 미완료가 있으면 확인 + 사유를 함께 보냄. 없으면 그냥 종료 (사유는 적었으면 남김) */
export function closeBody(preview: IncompletePreview, reason: string): CloseBody | { error: string } {
  const r = reason.trim();
  if (hasIncomplete(preview) && !r) return { error: "미완료가 있어 종료 사유가 필요합니다" };
  return { acknowledge_incomplete: hasIncomplete(preview), reason: r || null };
}

/** 종료 기록(AUDIT_SESSION_CLOSED)에서 화면에 보일 값 */
export interface ClosedInfo {
  closed_by: string;
  closed_at: string;
  reason: string | null;
  incomplete_count: number;
}

export function closedInfoOf(e: { actor: { actor_id: string }; occurred_at: string; payload: Record<string, unknown> } | undefined): ClosedInfo | null {
  if (!e) return null;
  const incomplete = Array.isArray(e.payload.incomplete) ? e.payload.incomplete.length : 0;
  return { closed_by: e.actor.actor_id, closed_at: e.occurred_at, reason: typeof e.payload.reason === "string" ? e.payload.reason : null, incomplete_count: incomplete };
}
