// 🔔 알림 데이터 (담당: 유수환). 실제 API: Audit Trail 조회(신예림, GET /audit-events) + Action Item 목록(유수환).
import { apiFetch } from "@/shared/api/client";
import type { ListResponse } from "@/shared/contracts";
import { USE_MOCK, mockDelay } from "@/mocks";
import { jsonActorHeaders } from "@/app/actor";
import { MOCK_AUDIT_EVENTS, MOCK_ITEM_PEOPLE } from "./mock";
import { NOTIFICATION_EVENT_TYPES, type AuditEvent, type ItemPeople } from "./rules";

export async function listNotificationEvents(audit_session_id: string): Promise<AuditEvent[]> {
  if (USE_MOCK) return mockDelay(MOCK_AUDIT_EVENTS);
  const types = NOTIFICATION_EVENT_TYPES.map((t) => `event_type=${t}`).join("&");
  const res = await apiFetch<ListResponse<AuditEvent>>(`/audit-events?audit_session_id=${audit_session_id}&${types}&order=newest&limit=100&offset=0`, {
    headers: jsonActorHeaders(),
  });
  return res.items;
}

export async function listItemPeople(audit_session_id: string): Promise<ItemPeople[]> {
  if (USE_MOCK) return mockDelay(MOCK_ITEM_PEOPLE);
  const res = await apiFetch<ListResponse<ItemPeople>>(`/action-items?audit_session_id=${audit_session_id}&limit=200&offset=0`, { headers: jsonActorHeaders() });
  return res.items;
}
