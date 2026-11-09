// Front Room API (제공: 유수환). 경로·필드는 PROPOSED (contracts §3).
import { apiFetch } from "@/shared/api/client";
import type { ActionItem, Auditor } from "@/shared/contracts";
import { MOCK_SESSION, USE_MOCK, type MockMessage } from "@/mocks";
import { mockServer } from "@/mocks/server.mock";
import { actorHeaders, jsonActorHeaders } from "@/app/actor";

/** 대화 메시지 — 저장 API 담당·경로 미정 (MOCK만 존재) */
export async function listMessages(): Promise<MockMessage[]> {
  return mockServer.listMessages();
}
export async function sendMessage(author: string, text: string): Promise<MockMessage> {
  return mockServer.sendMessage(author, text);
}

export interface CreateAuditRequestResult {
  audit_request_id: string;
  action_items: ActionItem[];
  /** 실제 API만: 추출 결과. FAILED면 원문은 저장됐고 Action Item을 직접 추가 (MOCK에는 없음) */
  extraction?: { status: "OK" | "FAILED"; message: string | null; model: string; prompt_version: string; corrections: string[] };
}

/** GET /api/v1/audit-sessions/{id}/auditors — 감사관 명단 (code 순) */
export async function listAuditors(): Promise<Auditor[]> {
  if (USE_MOCK) return mockServer.listAuditors();
  const res = await apiFetch<{ items: Auditor[] }>(`/audit-sessions/${MOCK_SESSION.audit_session_id}/auditors`, { headers: actorHeaders() });
  return res.items;
}

/** POST /api/v1/audit-requests — 요청 원문 등록 + Action Item DRAFT 추출. 요청한 감사관은 필수 (contracts §3.1) */
export async function createAuditRequest(message: MockMessage, auditor_id: string): Promise<CreateAuditRequestResult> {
  if (USE_MOCK) return mockServer.createAuditRequest(message.id, auditor_id);
  const res = await apiFetch<CreateAuditRequestResult>("/audit-requests", {
    method: "POST",
    headers: jsonActorHeaders(),
    body: JSON.stringify({ audit_session_id: MOCK_SESSION.audit_session_id, auditor_id, raw_text: message.text }),
  });
  mockServer.linkMessage(message.id, res.audit_request_id); // 대화 메시지는 아직 브라우저에만 있음
  return res;
}
