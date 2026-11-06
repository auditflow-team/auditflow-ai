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
  /** 실제 API만: 추출 결과. FAILED면 원문은 저장됐고 Action Item을 직접 추가 (MOCK에는 없음) */
  extraction?: { status: "OK" | "FAILED"; message: string | null; model: string; prompt_version: string; corrections: string[] };
}

/** POST /api/v1/audit-requests — 요청 원문 등록 + Action Item DRAFT 추출 */
export async function createAuditRequest(message: MockMessage): Promise<CreateAuditRequestResult> {
  if (USE_MOCK) return mockServer.createAuditRequest(message.id);
  const res = await apiFetch<CreateAuditRequestResult>("/audit-requests", {
    method: "POST",
    headers: jsonActorHeaders(),
    body: JSON.stringify({ audit_session_id: MOCK_SESSION.audit_session_id, raw_text: message.text }),
  });
  mockServer.linkMessage(message.id, res.audit_request_id); // 대화 메시지는 아직 브라우저에만 있음
  return res;
}
