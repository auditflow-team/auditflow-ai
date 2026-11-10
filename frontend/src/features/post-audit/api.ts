// Post-Audit 감사 종료 호출 (화면 담당: 유수환 / API: 신예림 POST /audit-sessions/{id}/close, contracts §3.5)
// 종료 여부는 별도 조회 API가 없어 Audit Trail의 AUDIT_SESSION_CLOSED 기록으로 읽습니다 (읽기만).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "@/shared/api/client";
import type { ListResponse } from "@/shared/contracts";
import { USE_MOCK, mockDelay } from "@/mocks";
import { getCurrentActor, jsonActorHeaders } from "@/app/actor";
import { listActionItems } from "@/features/action-items/api";
import { listTickets } from "@/features/evidence/api";
import type { AuditEvent } from "@/features/notifications/rules";
import { closedInfoOf, hasIncomplete, incompletePreview, type CloseBody, type ClosedInfo } from "./logic";

// ⚠️ MOCK — 종료 기록을 브라우저 메모리에 둠 (새로고침하면 다시 열림)
let mockClosed: AuditEvent | undefined;

async function mockClose(audit_session_id: string, body: CloseBody) {
  const actor = getCurrentActor();
  if (actor.role !== "QA_HEAD") throw new ApiError(403, "ROLE_NOT_ALLOWED", "QA Head만 감사를 종료할 수 있습니다", null);
  if (mockClosed) throw new ApiError(409, "INVALID_STATE_TRANSITION", "이미 종료된 감사 세션입니다", null);
  const preview = incompletePreview(await listActionItems(audit_session_id), (await listTickets(audit_session_id, true)).items);
  if (hasIncomplete(preview) && !(body.acknowledge_incomplete && body.reason))
    throw new ApiError(409, "INVALID_STATE_TRANSITION", "미완료 Action Item 또는 열린 Error가 있습니다. 확인과 사유가 필요합니다", null);
  mockClosed = {
    id: crypto.randomUUID(),
    event_type: "AUDIT_SESSION_CLOSED",
    actor,
    audit_session_id,
    entity_type: "audit_session",
    entity_id: audit_session_id,
    payload: { incomplete: preview.items.map((i) => ({ action_item_id: i.id, display_no: i.display_no, status: i.status })), reason: body.reason },
    occurred_at: new Date().toISOString(),
  };
  return mockDelay({ audit_session_id, status: "CLOSED" });
}

export async function closeSession(audit_session_id: string, body: CloseBody): Promise<unknown> {
  if (USE_MOCK) return mockClose(audit_session_id, body);
  return apiFetch(`/audit-sessions/${audit_session_id}/close`, { method: "POST", headers: jsonActorHeaders(), body: JSON.stringify(body) });
}

/** 종료됐으면 종료 기록, 아니면 null */
export async function getClosedInfo(audit_session_id: string): Promise<ClosedInfo | null> {
  if (USE_MOCK) return mockDelay(closedInfoOf(mockClosed));
  const res = await apiFetch<ListResponse<AuditEvent>>(
    `/audit-events?audit_session_id=${audit_session_id}&event_type=AUDIT_SESSION_CLOSED&order=newest&limit=1&offset=0`,
    { headers: jsonActorHeaders() },
  );
  return closedInfoOf(res.items[0]);
}

export function useClosedInfo(audit_session_id: string) {
  return useQuery({ queryKey: ["session-closed", audit_session_id], queryFn: () => getClosedInfo(audit_session_id), refetchInterval: 15_000 });
}

export function useCloseSession(audit_session_id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CloseBody) => closeSession(audit_session_id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["session-closed", audit_session_id] }),
  });
}
