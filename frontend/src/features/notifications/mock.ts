// ⚠️ MOCK — 🔔 알림 확인용 가짜 Audit Trail 기록 (담당: 유수환). 인원은 backend/app/demo_people.py, 문서는 시연 대본 S1 기준.
import { MOCK_SESSION } from "@/mocks";
import type { AuditEvent, ItemPeople } from "./rules";

const S = MOCK_SESSION.audit_session_id;
const A01 = "00000000-0000-4000-8000-0000000000b1";
const A02 = "00000000-0000-4000-8000-0000000000b2";
const A03 = "00000000-0000-4000-8000-0000000000b3";

export const MOCK_ITEM_PEOPLE: ItemPeople[] = [
  { id: A01, display_no: "A-01", title: "Validation Report", assignee_id: "val-1", reviewer_id: "qa-1" },
  { id: A02, display_no: "A-02", title: "Stability Test", assignee_id: "val-1", reviewer_id: "qa-1" },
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
  // A-02: 정하은이 "내 담당 아님"으로 김도윤에게 넘김 (담당자 본인 변경, contracts §3.1 P5)
  ev("e9", "ASSIGNEE_CHANGED", "2026-11-05T01:50:00Z", ["val-2", "ASSIGNEE"], A02, {
    before: { assignee_id: "val-2", reviewer_id: "qa-1" }, after: { assignee_id: "val-1", reviewer_id: "qa-1" },
    reason: "Stability는 김도윤 담당", trigger: "SELF", status: "ASSIGNED",
  }),
  ev("e8", "NOTIFICATION_SENT", "2026-11-05T02:00:00Z", ["system", "SCHEDULER"], A01, { offset_minutes: 30, recipients: ["val-1", "qa-1"] }),
];
