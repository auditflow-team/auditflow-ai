// 사무실 애니메이션 데이터 (담당: 유수환). 일정 칸·감사관은 유수환 API, 모두 15초마다 다시 읽습니다.
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/shared/api/client";
import { USE_MOCK, mockDelay, MOCK_ACTION_ITEMS, MOCK_AUDITORS } from "@/mocks";
import { jsonActorHeaders } from "@/app/actor";
import { listAuditors } from "@/features/front-room/api";
import type { ScheduleSlotLite } from "./scene";

export const FLOOR_REFRESH_MS = 15_000;

/**
 * ⚠️ MOCK 일정 — 화면을 열면 A-01(김도윤) 리뷰가 6분 뒤 시작하도록 지금 시각 기준으로 만듦.
 * 그래서 처음 열면 김도윤이 복도에서 "입장 대기 T-6"으로 서 있고, 실제 시간이 지나면 Front Room으로 들어갑니다.
 */
const t0 = Math.floor(Date.now() / 60_000) * 60_000;
const at = (min: number) => new Date(t0 + min * 60_000).toISOString();
export const MOCK_SLOTS: ScheduleSlotLite[] = [
  { id: "mock-slot-1", auditor_id: MOCK_AUDITORS[0].auditor_id, kind: "ACTION_ITEM", action_item_id: MOCK_ACTION_ITEMS[0].id, starts_at: at(6), ends_at: at(16), status: "CONFIRMED" },
  { id: "mock-slot-2", auditor_id: MOCK_AUDITORS[0].auditor_id, kind: "ACTION_ITEM", action_item_id: MOCK_ACTION_ITEMS[1].id, starts_at: at(40), ends_at: at(50), status: "CONFIRMED" },
  { id: "mock-slot-3", auditor_id: MOCK_AUDITORS[1].auditor_id, kind: "FIXED", action_item_id: null, starts_at: at(0), ends_at: at(30), status: "CONFIRMED" },
];

/** GET /api/v1/schedule-slots?audit_session_id=&status=CONFIRMED (§3.4) */
export async function listConfirmedSlots(audit_session_id: string): Promise<ScheduleSlotLite[]> {
  if (USE_MOCK) return mockDelay(MOCK_SLOTS);
  const res = await apiFetch<{ items: ScheduleSlotLite[] }>(`/schedule-slots?audit_session_id=${audit_session_id}&status=CONFIRMED`, {
    headers: jsonActorHeaders(),
  });
  return res.items;
}

export function useConfirmedSlots(audit_session_id: string) {
  return useQuery({ queryKey: ["office-floor-slots", audit_session_id], queryFn: () => listConfirmedSlots(audit_session_id), refetchInterval: FLOOR_REFRESH_MS });
}

export function useAuditors() {
  return useQuery({ queryKey: ["auditors"], queryFn: listAuditors, staleTime: 60_000 });
}
