/**
 * ⚠️ MOCK — Ready & Schedule 일정 칸을 브라우저 메모리에서 흉내 냅니다 (새로고침하면 초기화).
 * 실제: backend/app/api/schedule.py (GET·POST /schedule-slots, POST /schedule-slots/{id}/cancel).
 * 검사 순서·오류 코드·문구는 서버와 맞췄습니다. Audit Trail 기록(SCHEDULE_CONFIRMED·CANCELLED)은 하지 않습니다.
 */
import { ApiError } from "@/shared/api/client";
import type { ActionItem } from "@/shared/contracts";
import { getCurrentActor } from "@/app/actor";
import { findOverlap, kstDay, kstToIso, type ScheduleSlot } from "@/features/schedule/logic";
import { MOCK_ACTION_ITEMS, MOCK_AUDITORS, MOCK_SCHEDULE, MOCK_SESSION, mockDelay } from "./index";

/** MOCK 전용 감사 대기(AUDIT_READY) 건 — 배치 양식을 MOCK에서도 써 보기 위함 (Action Item 목록에는 넣지 않음) */
export const MOCK_READY_ITEMS: ActionItem[] = [
  { ...MOCK_ACTION_ITEMS[0], id: "00000000-0000-4000-8000-0000000000e1", display_no: "A-04", title: "VR-0412 검증 보고서 리뷰", status: "AUDIT_READY", row_version: 7 },
  { ...MOCK_ACTION_ITEMS[0], id: "00000000-0000-4000-8000-0000000000e2", display_no: "B-01", title: "STB-0107 안정성 시험 리뷰", status: "AUDIT_READY", evidence_type_codes: ["STABILITY"], row_version: 7 },
];

const today = kstDay(new Date().toISOString());
const slots: ScheduleSlot[] = MOCK_SCHEDULE.map((m) => {
  const starts_at = kstToIso(today, m.start);
  return {
    id: m.id,
    audit_session_id: MOCK_SESSION.audit_session_id,
    auditor_id: MOCK_AUDITORS.find((a) => a.code === m.auditor_code)!.auditor_id,
    kind: m.kind,
    action_item_id: null,
    label: m.label,
    starts_at,
    ends_at: new Date(Date.parse(starts_at) + m.minutes * 60_000).toISOString(),
    status: "CONFIRMED",
    cancel_reason: null,
  };
});

function requireScheduler() {
  if (getCurrentActor().role !== "SCHEDULER") throw new ApiError(403, "ROLE_NOT_ALLOWED", "일정 담당자(SCHEDULER)만 할 수 있습니다", null);
}

export const mockSchedule = {
  list: () => mockDelay(slots.map((s) => ({ ...s }))),

  create(body: { action_item_id: string; auditor_id: string; starts_at: string; ends_at: string }) {
    requireScheduler();
    if (Date.parse(body.ends_at) <= Date.parse(body.starts_at)) throw new ApiError(422, "VALIDATION_ERROR", "끝 시각은 시작 시각보다 뒤여야 합니다", null);
    const item = MOCK_READY_ITEMS.find((i) => i.id === body.action_item_id);
    if (!item) throw new ApiError(409, "INVALID_STATE_TRANSITION", "감사 대기(AUDIT_READY)인 Action Item만 배치할 수 있습니다", null);
    if (slots.some((s) => s.status === "CONFIRMED" && s.action_item_id === item.id))
      throw new ApiError(409, "INVALID_STATE_TRANSITION", "이미 확정된 일정이 있습니다. 바꾸려면 먼저 취소하세요", null);
    if (findOverlap(slots, body.auditor_id, body.starts_at, body.ends_at))
      throw new ApiError(409, "SCHEDULE_CONFLICT", "같은 감사관의 확정 일정과 시간이 겹칩니다", null);
    const slot: ScheduleSlot = {
      id: crypto.randomUUID(),
      audit_session_id: MOCK_SESSION.audit_session_id,
      auditor_id: body.auditor_id,
      kind: "ACTION_ITEM",
      action_item_id: item.id,
      label: `${item.display_no} ${item.title}`,
      starts_at: body.starts_at,
      ends_at: body.ends_at,
      status: "CONFIRMED",
      cancel_reason: null,
    };
    slots.push(slot);
    return mockDelay({ ...slot });
  },

  cancel(id: string, cancel_reason: string) {
    requireScheduler();
    if (!cancel_reason.trim()) throw new ApiError(422, "VALIDATION_ERROR", "취소 사유가 필요합니다", null);
    const slot = slots.find((s) => s.id === id);
    if (!slot) throw new ApiError(404, "NOT_FOUND", "일정이 없습니다", null);
    if (slot.status !== "CONFIRMED") throw new ApiError(409, "INVALID_STATE_TRANSITION", "이미 취소된 일정입니다", null);
    slot.status = "CANCELLED";
    slot.cancel_reason = cancel_reason.trim();
    return mockDelay({ ...slot });
  },
};
