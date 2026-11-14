// Back Room 통합 목록 규칙 (담당: 유수환, 2026-11-11 화면 구성). 화면과 분리해 테스트합니다.
// - Action Item 탭: 감사관·담당자·Status 필터, 정렬 = Response 지연 순(기본) 또는 내 담당 먼저
// - Error 탭: 규칙 검증(Error Ticket)과 사람이 만든 티켓(책임자 반려·담당자 문제 보고)을 한 목록에서
// Response = 지금 상태가 된 뒤 흐른 시간 (cardLogic과 같은 기준, 1시간 넘으면 빨간 표시. 표시만 하고 판단에 쓰지 않음)
import type { ActionItem, ActorContext } from "@/shared/contracts";
import { stageOf, type Stage } from "@/features/action-items/stage";
import { ELAPSED_WATCH_STATUSES, PRE_ASSIGNMENT_STATUSES, elapsedMinutes, isOverdue, sortForActor } from "@/features/action-items/cardLogic";
import { auditorCodeOf } from "@/features/command-center/logic";
import { rejectReasonLabel } from "./rejectReasons";

// ---------------------------------------------------------------- Action Item 탭

export type SortMode = "RESPONSE" | "MINE";

export interface ItemFilters {
  auditor: string | null;
  assignee: string | null;
  /** 화면 단계 이름 (stage.ts, 2026-11-13) — Pass·Fail은 Front Room 결과 */
  status: Stage | null;
  sort: SortMode;
}

export const EMPTY_ITEM_FILTERS: ItemFilters = { auditor: null, assignee: null, status: null, sort: "RESPONSE" };

/** lastResult: Action Item id → 마지막 Front Room 결과 값 (없으면 목록에 없음) */
export function filterItems<T extends ActionItem>(
  items: readonly T[], f: ItemFilters, lastResult: ReadonlyMap<string, string> = new Map(), fixing: ReadonlySet<string> = new Set(),
): T[] {
  return items.filter(
    (i) =>
      (!f.auditor || auditorCodeOf(i) === f.auditor) &&
      (!f.assignee || i.assignee_id === f.assignee) &&
      (!f.status || stageOf(i, lastResult.get(i.id), fixing.has(i.id)) === f.status),
  );
}

const byNo = (a: Pick<ActionItem, "display_no">, b: Pick<ActionItem, "display_no">) =>
  (a.display_no ?? "￿").localeCompare(b.display_no ?? "￿", "en", { numeric: true });

/**
 * RESPONSE: 사람이 움직여야 하는 상태(배정 완료·수집 중·검토 대기)를 오래된 순으로 먼저 → 그 밖(검증 중·감사 대기)을 오래된 순 →
 *           배정 전(확인 대기·확정)은 맨 뒤. 시각이 없으면 각 묶음의 뒤, 같으면 번호순
 * MINE: 기존 카드 순서 (내 담당 → 그 밖 → 배정 전, cardLogic.sortForActor)
 */
export function sortItems<T extends ActionItem>(items: readonly T[], mode: SortMode, me: ActorContext, now: number): T[] {
  if (mode === "MINE") return sortForActor(items, me);
  const group = (i: T) => (PRE_ASSIGNMENT_STATUSES.has(i.status) ? 2 : ELAPSED_WATCH_STATUSES.has(i.status) ? 0 : 1);
  const age = (i: T) => elapsedMinutes(i.status_changed_at, now) ?? -1;
  return [...items].sort((a, b) => group(a) - group(b) || age(b) - age(a) || byNo(a, b));
}

/** Response 칸 글자: 41분 · 1시간 12분 · 방금 · — (시각 없음) */
export function formatResponse(minutes: number | null): string {
  if (minutes === null) return "—";
  if (minutes < 1) return "방금";
  if (minutes < 60) return `${minutes}분`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h}시간 ${m}분` : `${h}시간`;
}

export function responseOf(item: ActionItem, now: number): { text: string; overdue: boolean } {
  return { text: formatResponse(elapsedMinutes(item.status_changed_at, now)), overdue: isOverdue(item, now) };
}

/** 감사관 목록 (번호 앞글자, 새 열 없이 자동) */
export function auditorCodes(items: readonly ActionItem[]): string[] {
  return [...new Set(items.map((i) => auditorCodeOf(i)).filter((c): c is string => !!c))].sort();
}

// ---------------------------------------------------------------- Error 탭

/** Error 탭에서 쓰는 티켓 칸 (예림님 Ticket 타입과 호환) */
export interface TicketLike {
  id: string;
  action_item_id: string;
  error_code: string;
  severity: string;
  status: string;
  message: string;
  created_at: string;
  created_stage: string | null;
  created_by: string | null;
  ticket_reason: string | null;
}

/** RULE = 규칙 검증(🤖) · REVIEWER = 책임자 반려(👤) · QA = QA Fail(👤, 2026-11-13) · ASSIGNEE = 담당자 문제 보고(👤) */
export type ErrorKind = "RULE" | "REVIEWER" | "QA" | "ASSIGNEE";

export function errorKind(t: Pick<TicketLike, "error_code" | "created_stage">): ErrorKind {
  if (t.error_code !== "OTHER") return "RULE";
  return t.created_stage === "REVIEWER" ? "REVIEWER" : t.created_stage === "QA" ? "QA" : "ASSIGNEE";
}

export const ERROR_KIND_LABEL: Record<ErrorKind, string> = { RULE: "규칙 검증", REVIEWER: "책임자 반려", QA: "QA Fail", ASSIGNEE: "문제 보고" };

/** 사유 칸 이름 (증빙 패널과 같은 한글) */
export const ERROR_REASON_LABEL: Record<string, string> = {
  DOC_MISSING: "누락",
  WRONG_VERSION: "구버전",
  SCOPE_MISMATCH: "범위 불일치",
  UNAPPROVED: "미승인",
  RESTRICTED: "공개 제한",
  POTENTIAL_GAP: "확인 필요",
  OTHER: "ETC",
};

export const CLOSED_TICKET_STATUSES: ReadonlySet<string> = new Set(["RESOLVED", "REJECTED"]);

/**
 * 한 Action Item = Error 한 건, 사유는 대표 1개 (2026-11-12 유수환 결정).
 * 한 건에 열린 티켓이 여러 개여도 화면에는 한 줄·한 사유로 보입니다. 대표 = 막는 것(BLOCKING) 먼저 →
 * 사유 순서(누락 → 구버전 → 범위 불일치 → 미승인 → 공개 제한 → 확인 필요 → ETC) → 먼저 생긴 것. 나머지 사유는 detail에 함께 적습니다.
 * 화면 표시만 바꿉니다 — 서버의 Error Ticket(신예림)은 그대로 여러 개입니다.
 */
const REASON_ORDER = ["DOC_MISSING", "WRONG_VERSION", "SCOPE_MISMATCH", "UNAPPROVED", "RESTRICTED", "POTENTIAL_GAP", "OTHER"];
const reasonRank = (code: string) => {
  const i = REASON_ORDER.indexOf(code);
  return i < 0 ? REASON_ORDER.length : i;
};

export function compareForRepresentative(
  a: Pick<TicketLike, "severity" | "error_code" | "created_at" | "id">,
  b: Pick<TicketLike, "severity" | "error_code" | "created_at" | "id">,
): number {
  const blocking = (t: typeof a) => (t.severity === "BLOCKING" ? 0 : 1);
  return blocking(a) - blocking(b) || reasonRank(a.error_code) - reasonRank(b.error_code) ||
    a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id);
}

/** 열린 티켓을 Action Item별로 묶어 대표 티켓과 전체 목록을 돌려줍니다 */
export function openTicketsByItem<T extends TicketLike>(tickets: readonly T[]): Map<string, { representative: T; all: T[] }> {
  const groups = new Map<string, T[]>();
  for (const t of tickets) {
    if (CLOSED_TICKET_STATUSES.has(t.status)) continue;
    groups.set(t.action_item_id, [...(groups.get(t.action_item_id) ?? []), t]);
  }
  const out = new Map<string, { representative: T; all: T[] }>();
  for (const [id, all] of groups) {
    const sorted = [...all].sort(compareForRepresentative);
    out.set(id, { representative: sorted[0], all: sorted });
  }
  return out;
}

export interface ErrorRow<T extends TicketLike = TicketLike, I extends ActionItem = ActionItem> {
  ticket: T;
  item: I | undefined;
  kind: ErrorKind;
  /** 짧은 사유 (규칙 오류 이름, 사람이 만든 티켓은 ETC) */
  reason: string;
  /** 커서를 올리면 보이는 전체 사유 (사람이 적은 사유 또는 규칙 메시지). 한 건에 티켓이 여러 개면 모두 이어서 */
  detail: string;
  /** 이 건의 열린 티켓 수 (대표 1개 + 나머지) */
  ticketCount: number;
}

export interface ErrorFilters {
  kind: ErrorKind | null;
  /** 만든 사람 (created_by). 규칙 검증은 없음 */
  by: string | null;
  reason: string | null;
}

export const EMPTY_ERROR_FILTERS: ErrorFilters = { kind: null, by: null, reason: null };

const ticketText = (t: Pick<TicketLike, "ticket_reason" | "message">) => t.ticket_reason ?? t.message;

/** 사유 칸 이름. 사람이 만든 티켓(OTHER: 책임자 반려·담당자 오류 등록)은 사유 창에서 고른 이름을 씁니다 (2026-11-13, 고르지 않은 예전 문장은 ETC) */
const reasonLabel = (t: Pick<TicketLike, "error_code" | "ticket_reason">) =>
  t.error_code === "OTHER" ? rejectReasonLabel(t.ticket_reason) : ERROR_REASON_LABEL[t.error_code] ?? t.error_code;

/**
 * 열린 티켓을 **Action Item당 한 줄**로 (대표 사유 1개), 오래된 건부터 (지연된 것부터).
 * 이 감사 세션 목록에 없는 건의 티켓도 남겨 두되 item은 비움
 */
export function buildErrorRows<T extends TicketLike, I extends ActionItem>(tickets: readonly T[], items: readonly I[]): ErrorRow<T, I>[] {
  const byId = new Map(items.map((i) => [i.id, i]));
  return [...openTicketsByItem(tickets).values()]
    .map(({ representative: t, all }) => ({
      ticket: t,
      item: byId.get(t.action_item_id),
      kind: errorKind(t),
      reason: reasonLabel(t),
      detail: all.length === 1 ? ticketText(t) : all.map((x) => `[${reasonLabel(x)}] ${ticketText(x)}`).join(" / "),
      ticketCount: all.length,
    }))
    .sort((a, b) => a.ticket.created_at.localeCompare(b.ticket.created_at) || a.ticket.id.localeCompare(b.ticket.id));
}

export function filterErrorRows<R extends ErrorRow>(rows: readonly R[], f: ErrorFilters): R[] {
  return rows.filter(
    (r) => (!f.kind || r.kind === f.kind) && (!f.by || r.ticket.created_by === f.by) && (!f.reason || r.reason === f.reason),
  );
}

// ---------------------------------------------------------------- 작업 창: 지금 누가 무엇을

export type WorkMode = "PRE_ASSIGNMENT" | "COLLECT" | "VALIDATING" | "REVIEW" | "RELEASE" | "FIX";

export function workModeOf(item: Pick<ActionItem, "status">, fromErrorTab: boolean): WorkMode {
  if (fromErrorTab) return "FIX";
  switch (item.status) {
    case "DRAFT":
    case "CONFIRMED":
      return "PRE_ASSIGNMENT";
    case "ASSIGNED":
    case "COLLECTING":
      return "COLLECT";
    case "SUBMITTED":
      return "VALIDATING";
    case "QA_REVIEW":
      return "REVIEW";
    case "AUDIT_READY":
      return "RELEASE";
  }
}

/**
 * 이 단계를 진행할 사람과, 지금 고른 역할로 진행할 수 있는지 (안내만 — 서버가 다시 확인).
 * person: 특정 사람이 정해진 경우 그 person_id (담당자·책임자), role: 필요한 역할
 */
export function whoActs(
  item: Pick<ActionItem, "status" | "assignee_id" | "reviewer_id">,
  mode: WorkMode,
  me: ActorContext,
): { role: string; person: string | null; canAct: boolean } {
  switch (mode) {
    case "COLLECT":
    case "FIX":
      return { role: "ASSIGNEE", person: item.assignee_id ?? null, canAct: me.role === "ASSIGNEE" && me.actor_id === item.assignee_id };
    case "REVIEW":
      return { role: "REVIEWER", person: item.reviewer_id ?? null, canAct: me.role === "REVIEWER" && me.actor_id === item.reviewer_id };
    case "RELEASE":
      return { role: "QA", person: null, canAct: me.role === "QA" };
    case "PRE_ASSIGNMENT":
      return { role: "BACK_ROOM_LEAD", person: null, canAct: false };
    case "VALIDATING":
      return { role: "SYSTEM", person: null, canAct: false };
  }
}

/**
 * 관련 문서 Top 5 검색에 넣어 볼 추천 검색어 (안내만 — 검색 입력은 사람이 직접 넣고 [검색]).
 * 지금 검색은 질의 문장만 쓰고 evidence_type_codes는 쓰지 않으므로(contracts §search, 매핑 TBD) 제목과 변경번호로 만듭니다.
 */
export function suggestedQuery(item: Pick<ActionItem, "title" | "change_number" | "lot_code">): string {
  const title = item.title.replace(/[·/,]+/g, " ").replace(/\s+/g, " ").trim();
  return [title, item.change_number ?? item.lot_code ?? ""].filter(Boolean).join(" ");
}
