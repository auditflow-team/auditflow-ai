// ⚠️ MOCK — 🔔 알림 확인용 가짜 Audit Trail 기록 (담당: 유수환). 인원은 backend/app/demo_people.py, 문서는 시연 대본 S1 기준.
import { MOCK_SESSION } from "@/mocks";
import type { AuditEvent, ItemPeople } from "./rules";

const S = MOCK_SESSION.audit_session_id;
const A01 = "00000000-0000-4000-8000-0000000000b1";
const A02 = "00000000-0000-4000-8000-0000000000b2";
const A03 = "00000000-0000-4000-8000-0000000000b3";

export const MOCK_ITEM_PEOPLE: ItemPeople[] = [
  { id: A01, display_no: "A-01", title: "Validation Report", assignee_id: "val-1", reviewer_id: "qa-1" },
  { id: A02, display_no: "A-02", title: "Stability Test", assignee_id: "val-2", reviewer_id: "qa-1" },
  { id: A03, display_no: "A-03", title: "Deviation · CAPA", assignee_id: "qa-2", reviewer_id: "qa-1" },
];

const ev = (id: string, event_type: string, at: string, actor: [string, string], entity: string | null, payload: Record<string, unknown>): AuditEvent => ({
  id, event_type, occurred_at: at, audit_session_id: S,
  actor: { actor_id: actor[0], role: actor[1], department_code: "QA" },
  entity_type: entity ? "action_item" : null, entity_id: entity, payload,
});

export const MOCK_AUDIT_EVENTS: AuditEvent[] = [
  ev("e1", "ACTION_ITEMS_EXTRACTED", "2026-11-05T01:42:10Z", ["scribe-1", "SCRIBE"], null, { status: "OK", action_item_ids: [A01, A02, A03] }),
  ev("e2", "DEPARTMENT_ASSIGNED", "2026-11-05T01:44:00Z", ["lead-1", "BACK_ROOM_LEAD"], A01, { assignee_id: "val-1", reviewer_id: "qa-1" }),
  ev("e3", "DEPARTMENT_ASSIGNED", "2026-11-05T01:44:05Z", ["lead-1", "BACK_ROOM_LEAD"], A03, { assignee_id: "qa-2", reviewer_id: "qa-1" }),
  ev("e4", "EVIDENCE_SUBMITTED", "2026-11-05T01:58:00Z", ["val-1", "ASSIGNEE"], A01, {}),
  { ...ev("e5", "ERROR_TICKET_CREATED", "2026-11-05T01:58:01Z", ["val-1", "ASSIGNEE"], null, { action_item_id: A01, error_code: "WRONG_VERSION" }), entity_type: "error_ticket", entity_id: "t1" },
  ev("e6", "QA_REVIEW_DECIDED", "2026-11-05T02:20:00Z", ["qa-1", "REVIEWER"], A01, { decision: "APPROVED" }),
  ev("e7", "SCHEDULE_CONFIRMED", "2026-11-05T02:22:00Z", ["lead-1", "SCHEDULER"], A01, { display_no: "A-01", assignee_id: "val-1", reviewer_id: "qa-1" }),
  ev("e8", "NOTIFICATION_SENT", "2026-11-05T02:00:00Z", ["system", "SCHEDULER"], A01, { offset_minutes: 30, recipients: ["val-1", "qa-1"] }),
];


/** [MOCK] 담당자 재배정 시 서버 Audit Trail 이벤트와 같은 모양으로 기록합니다. */
export function recordMockAssigneeChanged(event: {
  action_item_id: string;
  audit_session_id: string;
  actor: { actor_id: string; role: string; department_code: string | null };
  before: { assignee_id: string | null; reviewer_id: string | null };
  after: { assignee_id: string; reviewer_id: string };
  reason: string;
  trigger: "SELF" | "INACTIVE_REASSIGN";
  status: string;
}) {
  const eventId = `mock-reassign-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  MOCK_AUDIT_EVENTS.push({
    id: eventId,
    event_type: "ASSIGNEE_CHANGED",
    occurred_at: new Date().toISOString(),
    audit_session_id: event.audit_session_id,
    actor: event.actor,
    entity_type: "action_item",
    entity_id: event.action_item_id,
    payload: { before: event.before, after: event.after, reason: event.reason, trigger: event.trigger, status: event.status },
  });
  const linked = MOCK_ITEM_PEOPLE.find((item) => item.id === event.action_item_id);
  if (linked) {
    linked.assignee_id = event.after.assignee_id;
    linked.reviewer_id = event.after.reviewer_id;
  }
}
