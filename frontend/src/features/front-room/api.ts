// Front Room API (제공: 유수환). 경로·필드는 PROPOSED (contracts §3).
import { apiFetch } from "@/shared/api/client";
import type { ActionItem } from "@/shared/contracts";
import { MOCK_SESSION, USE_MOCK, type MockMessage } from "@/mocks";
import { mockServer } from "@/mocks/server.mock";
import { jsonActorHeaders } from "@/app/actor";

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
}

/** POST /api/v1/audit-requests — 요청 원문 등록 + Action Item DRAFT 추출 */
export async function createAuditRequest(message: MockMessage): Promise<CreateAuditRequestResult> {
  if (USE_MOCK) return mockServer.createAuditRequest(message.id);
  return apiFetch("/audit-requests", {
    method: "POST",
    headers: jsonActorHeaders(),
    body: JSON.stringify({ audit_session_id: MOCK_SESSION.audit_session_id, raw_text: message.text }),
  });
}
