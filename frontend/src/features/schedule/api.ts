// Ready & Schedule API (제공: 유수환, contracts §3.4). 서버: backend/app/api/schedule.py
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/shared/api/client";
import { USE_MOCK } from "@/mocks";
import { MOCK_READY_ITEMS, mockSchedule } from "@/mocks/schedule.mock";
import { jsonActorHeaders } from "@/app/actor";
import { listActionItems } from "@/features/action-items/api";
import type { ActionItem } from "@/shared/contracts";
import type { ScheduleSlot } from "./logic";

export interface PlaceSlotBody {
  action_item_id: string;
  auditor_id: string;
  starts_at: string; // UTC ISO
  ends_at: string;
}

/** GET /schedule-slots — 세션의 모든 칸 (고정 일정·휴식·취소 칸 포함) */
export async function listSlots(audit_session_id: string): Promise<ScheduleSlot[]> {
  if (USE_MOCK) return mockSchedule.list();
  return (await apiFetch<{ items: ScheduleSlot[] }>(`/schedule-slots?audit_session_id=${audit_session_id}`, { headers: jsonActorHeaders() })).items;
}

/** POST /schedule-slots — SCHEDULER만. 서버가 AUDIT_READY·겹침·중복을 검사하고 SCHEDULE_CONFIRMED를 기록 */
export async function placeSlot(body: PlaceSlotBody): Promise<ScheduleSlot> {
  if (USE_MOCK) return mockSchedule.create(body);
  return apiFetch(`/schedule-slots`, { method: "POST", headers: jsonActorHeaders(), body: JSON.stringify(body) });
}

/** POST /schedule-slots/{id}/cancel — SCHEDULER만, 사유 필수. 서버가 SCHEDULE_CANCELLED를 기록 (알림 예약도 취소됨) */
export async function cancelSlot(id: string, cancel_reason: string): Promise<ScheduleSlot> {
  if (USE_MOCK) return mockSchedule.cancel(id, cancel_reason);
  return apiFetch(`/schedule-slots/${id}/cancel`, { method: "POST", headers: jsonActorHeaders(), body: JSON.stringify({ cancel_reason }) });
}

/** 배치 후보를 고를 Action Item 목록. MOCK에는 AUDIT_READY 건이 없어 MOCK 전용 2건을 더함 */
async function listItemsForSchedule(audit_session_id: string): Promise<ActionItem[]> {
  const items = await listActionItems(audit_session_id);
  return USE_MOCK ? [...items, ...MOCK_READY_ITEMS] : items;
}

const SLOTS = ["schedule-slots"];

export function useSlots(audit_session_id: string) {
  return useQuery({ queryKey: [...SLOTS, audit_session_id], queryFn: () => listSlots(audit_session_id), refetchInterval: 15_000 });
}

export function useScheduleItems(audit_session_id: string) {
  return useQuery({ queryKey: ["schedule-items", audit_session_id], queryFn: () => listItemsForSchedule(audit_session_id), refetchInterval: 15_000 });
}

function useRefresh() {
  const qc = useQueryClient();
  return () => Promise.all([qc.invalidateQueries({ queryKey: SLOTS }), qc.invalidateQueries({ queryKey: ["schedule-items"] })]);
}

export function usePlaceSlot() {
  const refresh = useRefresh();
  return useMutation({ mutationFn: placeSlot, onSuccess: refresh });
}

export function useCancelSlot() {
  const refresh = useRefresh();
  return useMutation({ mutationFn: (v: { id: string; reason: string }) => cancelSlot(v.id, v.reason), onSuccess: refresh });
}
