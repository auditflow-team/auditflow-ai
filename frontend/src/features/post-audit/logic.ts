// Post-Audit 감사 종료 규칙 (담당: 유수환). 판단은 서버(신예림 close API)가 하고, 화면은 미리 보여 주기만 합니다.
// contracts §3.5: 미완료 = AUDIT_READY가 아닌 Action Item, 또는 열린 Error Ticket. 미완료가 있으면 확인 + 사유가 필요.
import type { ActionItem } from "@/shared/contracts";
import type { TicketLite } from "@/features/command-center/logic";
import type { AuditOutcome } from "@/features/front-room/results";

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

// ---------- ZIP Export (contracts §7, 판단은 서버 Release Gate) ----------

/** Content-Disposition에서 파일 이름 (filename* 우선). 없으면 기본 이름 */
export function fileNameFromDisposition(header: string | null, fallback = "AuditFlow_export.zip"): string {
  if (!header) return fallback;
  const star = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (star) {
    try {
      return decodeURIComponent(star[1].trim());
    } catch {
      // 잘못된 인코딩 → 아래 filename=
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  return plain ? plain[1].trim() : fallback;
}

export interface ExportLine {
  ok: boolean;
  at: string;
  who: string;
  text: string;
}

const BLOCK_TEXT: Record<string, string> = {
  NOTHING_TO_EXPORT: "막힘 — Release Gate를 통과한 문서 없음",
  FILE_CHANGED_AFTER_GATE: "막힘 — 만드는 중 문서 파일이 바뀜 (다시 시도)",
};

/** EXPORT_COMPLETED / EXPORT_BLOCKED 기록 → 화면 한 줄 */
export function exportLineOf(e: { event_type: string; actor: { actor_id: string }; occurred_at: string; payload: Record<string, unknown> }): ExportLine {
  if (e.event_type === "EXPORT_COMPLETED") {
    const docs = Array.isArray(e.payload.included) ? e.payload.included.length : 0;
    const files = Array.isArray(e.payload.placements) ? e.payload.placements.length : 0;
    return { ok: true, at: e.occurred_at, who: e.actor.actor_id, text: `문서 ${docs}건 (파일 ${files}개)` };
  }
  const reason = typeof e.payload.reason === "string" ? e.payload.reason : "";
  return { ok: false, at: e.occurred_at, who: e.actor.actor_id, text: BLOCK_TEXT[reason] ?? `막힘 — ${reason || "사유 없음"}` };
}

// ---------- 2026-11-14 화면 피드백: 감사 결과 미처리 (화면 안내용, 서버 종료 판단에는 들어가지 않음) ----------
export type ResultPendingReason = "NO_RESULT" | "AUDITED_ONLY" | "FAIL_UNCLASSIFIED";
export const RESULT_PENDING_LABEL: Record<ResultPendingReason, string> = {
  NO_RESULT: "감사 결과 없음",
  AUDITED_ONLY: "Pass/Fail 미지정",
  FAIL_UNCLASSIFIED: "Fail Major/Minor 미지정",
};

/** 감사 대기(AUDIT_READY) 건 중 결과가 덜 정해진 건: 기록 없음 · 감사 완료만 · 분류 전 Fail. 번호순 */
export function resultPending(
  items: readonly ActionItem[],
  outcomes: ReadonlyMap<string, AuditOutcome | null>,
): { item: Pick<ActionItem, "id" | "display_no" | "title">; reason: ResultPendingReason }[] {
  const out: { item: Pick<ActionItem, "id" | "display_no" | "title">; reason: ResultPendingReason }[] = [];
  for (const i of items) {
    if (i.status !== "AUDIT_READY") continue; // 그 밖의 상태는 incompletePreview가 이미 미완료로 보여 줌
    const o = outcomes.get(i.id) ?? null;
    const reason: ResultPendingReason | null = o === null ? "NO_RESULT" : o === "AUDITED" ? "AUDITED_ONLY" : o === "FAIL_CONSIDERING" ? "FAIL_UNCLASSIFIED" : null;
    if (reason) out.push({ item: { id: i.id, display_no: i.display_no, title: i.title }, reason });
  }
  return out.sort((a, b) => (a.item.display_no ?? "￿").localeCompare(b.item.display_no ?? "￿", "en", { numeric: true }));
}
