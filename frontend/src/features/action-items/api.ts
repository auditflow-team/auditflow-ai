// Action Item API (제공: 유수환, contracts §3). 경로는 PROPOSED.
import { apiFetch } from "@/shared/api/client";
import type { ActionItem, ListResponse, ScopeField } from "@/shared/contracts";
import { USE_MOCK } from "@/mocks";
import { mockServer, type ReassignBody } from "@/mocks/server.mock";
import { jsonActorHeaders } from "@/app/actor";

/** DRAFT 수정. 범위 칸은 선택 — 보내지 않으면 서버의 추출 값 유지 (2026-11-11 확인 화면에서 범위 칸 숨김) */
export type ActionItemPatch = Pick<ActionItem, "title" | "description" | "evidence_type_codes"> & Partial<Pick<ActionItem, ScopeField>>;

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

/**
 * [MOCK 전용] 확인 대기 Action Item 삭제. 실제 서버 기능이 아직 없어 실제 API 모드에서는 부르지 않습니다
 * (화면에서 버튼을 끔). 서버 구현은 신예림 합의 후 — contracts §3.1 PROPOSED
 */
export const DISCARD_SUPPORTED = USE_MOCK;
export async function discardActionItem(id: string): Promise<void> {
  if (USE_MOCK) return mockServer.discardActionItem(id);
  throw new Error("Action Item 삭제는 아직 서버 기능이 없습니다 (MOCK에서만 동작)");
}

/** 수동 추가 (source: MANUAL) */
export async function addManualActionItem(audit_request_id: string): Promise<ActionItem> {
  if (USE_MOCK) return mockServer.addManualActionItem(audit_request_id);
  return apiFetch(`/action-items`, { method: "POST", headers: jsonActorHeaders(), body: JSON.stringify({ audit_request_id, source: "MANUAL" }) });
}

/**
 * 담당자 변경 (contracts §3.1 P5) — 담당자 본인, 또는 담당자·책임자가 비활성일 때 BACK_ROOM_LEAD.
 * 책임자는 서버가 새 담당자의 등록 책임자로 정합니다. 서버가 ASSIGNEE_CHANGED를 기록합니다.
 */
export async function reassignActionItem(id: string, body: ReassignBody): Promise<ActionItem> {
  if (USE_MOCK) return mockServer.reassignActionItem(id, body);
  return apiFetch(`/action-items/${id}/reassign`, { method: "POST", headers: jsonActorHeaders(), body: JSON.stringify(body) });
}
