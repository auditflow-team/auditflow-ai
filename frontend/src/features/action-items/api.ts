// Action Item API (제공: 유수환, contracts §3). 경로는 PROPOSED.
import { apiFetch } from "@/shared/api/client";
import type { ActionItem, ActorContext, ListResponse, ScopeField } from "@/shared/contracts";
import { USE_MOCK } from "@/mocks";
import { mockServer } from "@/mocks/server.mock";
import { jsonActorHeaders } from "@/app/actor";

export type ActionItemPatch = Pick<ActionItem, "title" | "description" | "evidence_type_codes" | ScopeField>;

export interface PersonSummary {
  person_id: string;
  name: string;
  department_code: string;
  roles: string[];
  reviewer_id: string | null;
  active: boolean;
}

export interface ReassignActionItemInput {
  id: string;
  new_assignee_id: string | null;
  reason: string;
  expected_row_version?: number;
}

export async function listPeople(): Promise<PersonSummary[]> {
  if (USE_MOCK) return mockServer.listPeople();
  const response = await apiFetch<ListResponse<PersonSummary>>("/people?limit=200&offset=0", { headers: jsonActorHeaders() });
  return response.items;
}

export async function reassignActionItem(input: ReassignActionItemInput): Promise<ActionItem> {
  if (USE_MOCK) return mockServer.reassignActionItem(input);
  const { id, ...body } = input;
  return apiFetch<ActionItem>(`/action-items/${id}/reassign`, {
    method: "POST",
    headers: jsonActorHeaders(),
    body: JSON.stringify(body),
  });
}

export async function listActionItems(audit_session_id: string): Promise<ActionItem[]> {
  if (USE_MOCK) return mockServer.listActionItems();
  return (await apiFetch<ListResponse<ActionItem>>(`/action-items?audit_session_id=${audit_session_id}&limit=50&offset=0`, { headers: jsonActorHeaders() })).items;
}

/** DRAFT 수정 → 서버가 ACTION_ITEM_EDITED 기록 */
export async function updateActionItem(id: string, patch: ActionItemPatch): Promise<ActionItem> {
  if (USE_MOCK) return mockServer.updateActionItem(id, patch);
  return apiFetch(`/action-items/${id}`, { method: "PATCH", headers: jsonActorHeaders(), body: JSON.stringify(patch) });
}

/**
 * 확인 → 서버가 CONFIRMED 전이 + 부서 매핑 규칙 적용 (ACTION_ITEM_CONFIRMED, DEPARTMENT_ASSIGNED 기록)
 * unrestricted_scope_fields: 빈 범위 칸 중 사용자가 '제한 없음'을 체크한 칸 (contracts §3.1)
 */
export async function confirmActionItem(id: string, unrestricted_scope_fields: ScopeField[]): Promise<ActionItem> {
  if (USE_MOCK) return mockServer.confirmActionItem(id, unrestricted_scope_fields);
  return apiFetch(`/action-items/${id}/confirm`, { method: "POST", headers: jsonActorHeaders(), body: JSON.stringify({ unrestricted_scope_fields }) });
}

/** 수동 추가 (source: MANUAL) */
export async function addManualActionItem(audit_request_id: string): Promise<ActionItem> {
  if (USE_MOCK) return mockServer.addManualActionItem(audit_request_id);
  return apiFetch(`/action-items`, { method: "POST", headers: jsonActorHeaders(), body: JSON.stringify({ audit_request_id, source: "MANUAL" }) });
}
