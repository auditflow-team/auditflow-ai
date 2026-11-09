// 🔔 화면 알림 규칙 (담당: 유수환). 2026-11-06 결정: 알림 테이블을 따로 두지 않고 Audit Trail 기록(contracts §6.1)에서
// "지금 행동하는 사람"과 관련된 이벤트를 골라 보여 줍니다. 받는 사람·문구는 이 표 한 곳만 고치면 바뀝니다.
// 시각 기준 알림(일정 30분·10분 전)은 최윤지 스케줄러가 보내고(NOTIFICATION_SENT), 여기서는 그 기록을 보여 주기만 합니다.
import type { ActorContext } from "@/shared/contracts";

/** GET /api/v1/audit-events 항목 (contracts §6.2) */
export interface AuditEvent {
  id: string;
  event_type: string;
  actor: { actor_id: string; role: string; department_code: string | null };
  audit_session_id: string | null;
  entity_type: string | null;
  entity_id: string | null;
  payload: Record<string, unknown>;
  occurred_at: string; // ISO UTC
}

/** 알림 계산에 필요한 Action Item 정보 (contracts §3.1 필드 일부) */
export interface ItemPeople {
  id: string;
  display_no?: string | null;
  title?: string;
  assignee_id: string | null;
  reviewer_id: string | null;
}

export interface Notification {
  id: string; // = 이벤트 id
  title: string;
  detail: string;
  occurred_at: string;
  action_item_id: string | null;
}

interface Ctx {
  event: AuditEvent;
  me: ActorContext;
  item: ItemPeople | null;
  /** person_id → 이름 (인원 조회 API). 없으면 ID 그대로 */
  names: ReadonlyMap<string, string>;
}

interface Rule {
  /** 알림 번호 (2026-11-06 알림 목록 1~7, 2026-11-09 8번 추가) */
  no: number;
  event_type: string;
  /** 이 사람이 받는지 */
  to: (c: Ctx) => boolean;
  title: (c: Ctx) => string;
  /** 본인이 한 행동이면 알리지 않음 (기본 true). 자동 결과(규칙 검증 티켓, 스케줄러 알림)는 본인 요청이 계기여도 알림 */
  skipSelf?: (c: Ctx) => boolean;
}

const str = (v: unknown) => (typeof v === "string" ? v : null);
const label = (c: Ctx) => c.item?.display_no ?? c.item?.title ?? "Action Item";
const isAssignee = (c: Ctx, id: string | null | undefined) => !!id && c.me.actor_id === id && c.me.role === "ASSIGNEE";
const isReviewer = (c: Ctx, id: string | null | undefined) => !!id && c.me.actor_id === id && c.me.role === "REVIEWER";
const nameOf = (c: Ctx, id: string | null) => (id ? c.names.get(id) ?? id : "없음");
/** ASSIGNEE_CHANGED payload의 before/after (contracts §3.1 담당자 변경 API) */
const side = (c: Ctx, key: "before" | "after", field: "assignee_id" | "reviewer_id") => {
  const v = c.event.payload[key];
  return v && typeof v === "object" ? str((v as Record<string, unknown>)[field]) : null;
};
const assigneeChanged = (c: Ctx) => side(c, "before", "assignee_id") !== side(c, "after", "assignee_id");

export const NOTIFICATION_RULES: readonly Rule[] = [
  {
    no: 1,
    event_type: "ACTION_ITEMS_EXTRACTED",
    to: (c) => c.me.role === "BACK_ROOM_LEAD" && c.event.payload.status !== "FAILED",
    title: () => "감사관 요청으로 Action Item 초안이 생겼습니다 — 확인해 주세요",
  },
  {
    no: 2,
    event_type: "DEPARTMENT_ASSIGNED",
    to: (c) => isAssignee(c, str(c.event.payload.assignee_id)),
    title: (c) => `${label(c)} 담당으로 배정됐습니다 — 문서를 준비해 주세요`,
  },
  {
    no: 3,
    event_type: "EVIDENCE_SUBMITTED",
    to: (c) => isReviewer(c, c.item?.reviewer_id),
    title: (c) => `${label(c)} 증빙이 제출됐습니다 — 검토해 주세요`,
  },
  {
    no: 4,
    event_type: "ERROR_TICKET_CREATED",
    to: (c) => isAssignee(c, c.item?.assignee_id) || isReviewer(c, c.item?.reviewer_id),
    // 규칙 검증 티켓은 제출한 본인 요청 안에서 생기므로 본인에게도 알림. 사람이 만든 OTHER는 만든 사람에게는 알리지 않음
    skipSelf: (c) => c.event.payload.error_code === "OTHER",
    title: (c) => {
      const reason = str(c.event.payload.reason);
      const code = str(c.event.payload.error_code) ?? "오류";
      return reason ? `${label(c)} 반려: ${reason}` : `${label(c)} Error (${code}) — 보완해 주세요`;
    },
  },
  {
    no: 5,
    event_type: "QA_REVIEW_DECIDED",
    to: (c) => c.event.payload.decision === "APPROVED" && (c.me.role === "SCHEDULER" || c.me.role === "QA"),
    title: (c) => (c.me.role === "QA" ? `${label(c)} 감사 대기 — 공개 승인이 필요합니다` : `${label(c)} 감사 대기 — 일정에 배치해 주세요`),
  },
  {
    no: 6,
    event_type: "SCHEDULE_CONFIRMED",
    to: (c) => isAssignee(c, str(c.event.payload.assignee_id)) || isReviewer(c, str(c.event.payload.reviewer_id)),
    title: (c) => `${str(c.event.payload.display_no) ?? label(c)} Front Room 일정이 확정됐습니다`,
  },
  {
    // 8. 담당자 변경 → 새 담당자 + Back Room Lead (2026-11-09 결정, 최윤지 확인)
    no: 8,
    event_type: "ASSIGNEE_CHANGED",
    to: (c) => (assigneeChanged(c) && isAssignee(c, side(c, "after", "assignee_id"))) || c.me.role === "BACK_ROOM_LEAD",
    title: (c) => {
      const why = str(c.event.payload.reason);
      const reasonText = why ? ` (사유: ${why})` : "";
      if (c.me.role === "ASSIGNEE") return `${label(c)} 담당으로 바뀌었습니다 — 문서를 준비해 주세요${reasonText}`;
      if (!assigneeChanged(c)) {
        return `${label(c)} 책임자가 ${nameOf(c, side(c, "before", "reviewer_id"))} → ${nameOf(c, side(c, "after", "reviewer_id"))}(으)로 다시 지정됐습니다${reasonText}`;
      }
      return `${label(c)} 담당자가 ${nameOf(c, side(c, "before", "assignee_id"))} → ${nameOf(c, side(c, "after", "assignee_id"))}(으)로 바뀌었습니다${reasonText}`;
    },
  },
  {
    no: 7,
    event_type: "NOTIFICATION_SENT",
    to: (c) => Array.isArray(c.event.payload.recipients) && (c.event.payload.recipients as unknown[]).includes(c.me.actor_id),
    skipSelf: () => false,
    title: (c) => {
      const m = c.event.payload.offset_minutes;
      return typeof m === "number" ? `${label(c)} Front Room 시작 ${m}분 전입니다` : `${label(c)} 일정 알림`;
    },
  },
];

/** 규칙에 쓰는 이벤트 종류 (조회 필터용) */
export const NOTIFICATION_EVENT_TYPES = [...new Set(NOTIFICATION_RULES.map((r) => r.event_type))];

function actionItemIdOf(e: AuditEvent): string | null {
  if (e.entity_type === "action_item") return e.entity_id;
  return str(e.payload.action_item_id);
}

/** 이벤트 목록 → 이 사람의 알림 (최신순). 본인이 한 행동은 알리지 않습니다. */
export function notificationsFor(
  events: readonly AuditEvent[],
  me: ActorContext,
  items: readonly ItemPeople[],
  names: ReadonlyMap<string, string> = new Map(),
): Notification[] {
  const byId = new Map(items.map((i) => [i.id, i]));
  const out: Notification[] = [];
  for (const event of events) {
    const action_item_id = actionItemIdOf(event);
    const ctx: Ctx = { event, me, item: action_item_id ? byId.get(action_item_id) ?? null : null, names };
    const self = event.actor.actor_id === me.actor_id;
    const rule = NOTIFICATION_RULES.find((r) => r.event_type === event.event_type && !(self && (r.skipSelf?.(ctx) ?? true)) && r.to(ctx));
    if (!rule) continue;
    out.push({ id: event.id, title: rule.title(ctx), detail: `${event.actor.actor_id} · ${event.actor.role}`, occurred_at: event.occurred_at, action_item_id });
  }
  return out.sort((a, b) => b.occurred_at.localeCompare(a.occurred_at));
}
