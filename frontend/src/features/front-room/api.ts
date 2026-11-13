// Front Room API (제공: 유수환). 경로·필드는 PROPOSED (contracts §3).
import { apiFetch } from "@/shared/api/client";
import type { ActionItem, Auditor } from "@/shared/contracts";
import { MOCK_MESSAGES, MOCK_SESSION, USE_MOCK, type MockMessage } from "@/mocks";
import { mockServer } from "@/mocks/server.mock";
import { actorHeaders, jsonActorHeaders } from "@/app/actor";

/** GET /api/v1/audit-requests 한 행 — 서버에 저장된 '감사 요청으로 등록한' 원문 */
export interface AuditRequestRow {
  audit_request_id: string;
  audit_session_id: string;
  auditor_id: string;
  auditor_code: string;
  raw_text: string;
  received_by: string | null;
  received_at: string; // UTC
  action_item_count: number;
}

export async function listAuditRequests(): Promise<AuditRequestRow[]> {
  const res = await apiFetch<{ items: AuditRequestRow[] }>(`/audit-requests?audit_session_id=${MOCK_SESSION.audit_session_id}`, {
    headers: actorHeaders(),
  });
  return res.items;
}

const DEMO_MESSAGE_IDS = new Set(MOCK_MESSAGES.map((m) => m.id));

/**
 * 대화 메시지. 메시지 저장 API는 없습니다 (contracts §9).
 * - MOCK: 브라우저 안 시연 대화 그대로
 * - 실제 API: **등록한 감사 요청은 서버에서** 다시 읽어 새로고침해도 남고, 등록하지 않은 메모만 이 브라우저에 있습니다.
 *   시연용 예시 대화(MOCK_MESSAGES)는 실제 세션 내용이 아니므로 보여 주지 않습니다.
 */
export async function listMessages(): Promise<MockMessage[]> {
  const local = await mockServer.listMessages();
  if (USE_MOCK) return local;
  const saved = await listAuditRequests();
  const fromServer: MockMessage[] = saved.map((r) => ({
    id: `request-${r.audit_request_id}`,
    auditor_code: r.auditor_code,
    created_at: r.received_at,
    text: r.raw_text,
    audit_request_id: r.audit_request_id,
  }));
  const savedIds = new Set(saved.map((r) => r.audit_request_id));
  const localOnly = local.filter((m) => !DEMO_MESSAGE_IDS.has(m.id) && !(m.audit_request_id && savedIds.has(m.audit_request_id)));
  return [...fromServer, ...localOnly].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
}
export async function sendMessage(text: string, auditor_code: string | null): Promise<MockMessage> {
  return mockServer.sendMessage(text, auditor_code);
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
export async function createAuditRequest(message: MockMessage, auditor_id: string, auditor_code: string | null = null): Promise<CreateAuditRequestResult> {
  if (USE_MOCK) return mockServer.createAuditRequest(message.id, auditor_id);
  const res = await apiFetch<CreateAuditRequestResult>("/audit-requests", {
    method: "POST",
    headers: jsonActorHeaders(),
    body: JSON.stringify({ audit_session_id: MOCK_SESSION.audit_session_id, auditor_id, raw_text: message.text }),
  });
  mockServer.linkMessage(message.id, res.audit_request_id, auditor_code); // 대화 메시지는 아직 브라우저에만 있음
  return res;
}
