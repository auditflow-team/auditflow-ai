// Front Room 결과 (담당: 유수환, contracts §5-H). 대응 중 · Pass · Fail — Action Item 상태가 아니라 이력입니다.
// 서버: POST /action-items/{id}/front-room-results, GET /front-room-results?audit_session_id=
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "@/shared/api/client";
import { USE_MOCK, mockDelay } from "@/mocks";
import { getCurrentActor, jsonActorHeaders } from "@/app/actor";

export type FrontRoomResultValue = "IN_FRONT_ROOM" | "PASS" | "FAIL";

export interface FrontRoomResult {
  id: string;
  audit_session_id: string;
  action_item_id: string;
  result: FrontRoomResultValue;
  memo: string | null;
  recorded_by: string;
  recorded_at: string;
}

export const RESULT_LABEL: Record<FrontRoomResultValue, string> = { IN_FRONT_ROOM: "대응 중", PASS: "Pass", FAIL: "Fail" };
export const RESULT_TONE: Record<FrontRoomResultValue, "front" | "ok" | "bad"> = { IN_FRONT_ROOM: "front", PASS: "ok", FAIL: "bad" };

/** 건별 현재 결과 = 가장 최근 기록 */
export function latestByItem(rows: readonly FrontRoomResult[]): Map<string, FrontRoomResult> {
  const out = new Map<string, FrontRoomResult>();
  for (const r of rows) {
    const cur = out.get(r.action_item_id);
    if (!cur || r.recorded_at > cur.recorded_at) out.set(r.action_item_id, r);
  }
  return out;
}

// ⚠️ MOCK — 브라우저 메모리 이력 (새로고침하면 사라짐). 권한·상태 검사는 서버에서만
const mockRows: FrontRoomResult[] = [];

export async function listResults(audit_session_id: string): Promise<FrontRoomResult[]> {
  if (USE_MOCK) return mockDelay([...mockRows].sort((a, b) => b.recorded_at.localeCompare(a.recorded_at)));
  return (await apiFetch<{ items: FrontRoomResult[] }>(`/front-room-results?audit_session_id=${audit_session_id}`, { headers: jsonActorHeaders() })).items;
}

export async function recordResult(audit_session_id: string, action_item_id: string, result: FrontRoomResultValue, memo: string): Promise<FrontRoomResult> {
  if (USE_MOCK) {
    const actor = getCurrentActor();
    if (actor.role !== "SCRIBE" && actor.role !== "ASSIGNEE") throw new ApiError(403, "ACCESS_DENIED", "Front Room 결과는 SCRIBE 또는 그 건의 담당자만 기록합니다", null);
    const row: FrontRoomResult = { id: crypto.randomUUID(), audit_session_id, action_item_id, result, memo: memo.trim() || null, recorded_by: actor.actor_id, recorded_at: new Date().toISOString() };
    mockRows.push(row);
    return mockDelay(row);
  }
  return apiFetch(`/action-items/${action_item_id}/front-room-results`, {
    method: "POST",
    headers: jsonActorHeaders(),
    body: JSON.stringify({ result, memo: memo.trim() || null }),
  });
}

const KEY = ["front-room-results"];

export function useFrontRoomResults(audit_session_id: string) {
  return useQuery({ queryKey: [...KEY, audit_session_id], queryFn: () => listResults(audit_session_id), refetchInterval: 15_000 });
}

export function useRecordResult(audit_session_id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { action_item_id: string; result: FrontRoomResultValue; memo: string }) => recordResult(audit_session_id, v.action_item_id, v.result, v.memo),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
