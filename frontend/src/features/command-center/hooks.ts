// Command Center 데이터 (담당: 유수환). 모두 15초마다 다시 읽습니다 (🔔 알림과 같은 주기, 2026-11-09 결정).
// Error 목록·Audit 기록은 신예림 API를 호출만 합니다 (파일 수정 없음).
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/shared/api/client";
import type { ListResponse } from "@/shared/contracts";
import { USE_MOCK, mockDelay } from "@/mocks";
import { jsonActorHeaders } from "@/app/actor";
import { listActionItems } from "@/features/action-items/api";
import { listTickets } from "@/features/evidence/api";
import { MOCK_AUDIT_EVENTS } from "@/features/notifications/mock";
import type { AuditEvent } from "@/features/notifications/rules";
import { FEED_EVENT_TYPES, FEED_LIMIT } from "./activity";

export const REFRESH_MS = 15_000;

/** Action Item 목록 — Back Room과 같은 queryKey라 한쪽에서 바꾸면 함께 갱신됨 */
export function useLiveActionItems(audit_session_id: string) {
  return useQuery({
    queryKey: ["action-items", audit_session_id],
    queryFn: () => listActionItems(audit_session_id),
    refetchInterval: REFRESH_MS,
  });
}

/** 열린 Error Ticket (GET /error-tickets?open_only=true) */
export function useOpenTickets(audit_session_id: string) {
  return useQuery({
    queryKey: ["command-center-tickets", audit_session_id],
    queryFn: async () => (await listTickets(audit_session_id, true)).items,
    refetchInterval: REFRESH_MS,
  });
}

export async function listActivity(audit_session_id: string): Promise<AuditEvent[]> {
  if (USE_MOCK) {
    const wanted = new Set<string>(FEED_EVENT_TYPES);
    const rows = MOCK_AUDIT_EVENTS.filter((e) => wanted.has(e.event_type)).sort((a, b) => b.occurred_at.localeCompare(a.occurred_at));
    return mockDelay(rows.slice(0, FEED_LIMIT));
  }
  const types = FEED_EVENT_TYPES.map((t) => `event_type=${t}`).join("&");
  const res = await apiFetch<ListResponse<AuditEvent>>(
    `/audit-events?audit_session_id=${audit_session_id}&${types}&order=newest&limit=${FEED_LIMIT}&offset=0`,
    { headers: jsonActorHeaders() },
  );
  return res.items;
}

export function useActivity(audit_session_id: string) {
  return useQuery({ queryKey: ["command-center-activity", audit_session_id], queryFn: () => listActivity(audit_session_id), refetchInterval: REFRESH_MS });
}
