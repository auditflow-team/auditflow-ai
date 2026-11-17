// 증빙·검증·Error Ticket·QA·공개 승인 API (제공: 신예림, backend/app/api/governance.py). 경로는 contracts §3 PROPOSED.
// USE_MOCK(유수환 mocks)이 켜져 있으면 이 폴더의 MOCK(evidence mock.ts)을 씁니다.
import { apiFetch } from "@/shared/api/client";
import { jsonActorHeaders } from "@/app/actor";
import type { ActorContext, DocRef, ErrorTicketStatus } from "@/shared/contracts";
import { USE_MOCK } from "@/mocks";
import { evidenceMock } from "./mock";
import type { EvidenceStatus, MockSearchResult, QaPage, ReleaseApproval, SubmissionResult, Ticket, TicketPage } from "./types";

/** [MOCK] 요청 주체 전달: 서버 get_actor가 헤더를 읽음 (contracts §1 TBD) */
function actorHeaders(actor: ActorContext): HeadersInit {
  return { "X-Actor-Id": actor.actor_id, "X-Actor-Role": actor.role, ...(actor.department_code ? { "X-Actor-Department": actor.department_code } : {}) };
}
const post = <T,>(path: string, actor: ActorContext, body: unknown) =>
  apiFetch<T>(path, { method: "POST", headers: { "Content-Type": "application/json", ...actorHeaders(actor) }, body: JSON.stringify(body) });

/**
 * [MOCK] 검색 패널(최윤지, features/search/SearchPanel.tsx)이 실제 검색 API 연결 전까지 쓰는 MOCK 검색 결과.
 * 증빙 패널은 쓰지 않습니다. 증빙 후보는 검색 패널이 Back Room context의 addCandidate로 넘깁니다 (contracts §5-E).
 */
export async function listMockSearchResults(actionItemId: string): Promise<MockSearchResult[]> {
  return USE_MOCK ? evidenceMock.searchResults(actionItemId) : [];
}

/** 업로드 문서는 사내 문서관리 문서와 구분되게 제목 앞에 표시 (2026-11-14) — 증빙 화면·Front Room 제시가 모두 이 조회를 씀 */
export const UPLOAD_LABEL = "[업로드 문서]";
const labelUploads = (st: EvidenceStatus): EvidenceStatus => ({
  ...st,
  selections: st.selections.map((s) => (s.uploaded ? { ...s, title: `${UPLOAD_LABEL} ${s.title ?? ""}`.trim() } : s)),
});

export async function getEvidence(actionItemId: string): Promise<EvidenceStatus> {
  if (USE_MOCK) return labelUploads(await evidenceMock.status(actionItemId));
  return labelUploads(await apiFetch<EvidenceStatus>(`/action-items/${actionItemId}/evidence`, { headers: jsonActorHeaders() })); // 조회도 요청 주체 확인
}

export async function selectEvidence(actionItemId: string, document: DocRef, actor: ActorContext): Promise<unknown> {
  if (USE_MOCK) return evidenceMock.select(actionItemId, document);
  return post(`/action-items/${actionItemId}/evidence`, actor, { document });
}

/** 담당자 PDF 업로드 (2026-11-13 ADR-018, 유수환). 본문 = PDF 바이트, 파일 이름은 X-File-Name(URL 인코딩). 그 건의 담당자만 */
export async function uploadEvidence(actionItemId: string, file: File, actor: ActorContext): Promise<unknown> {
  if (USE_MOCK) return evidenceMock.upload(actionItemId, file.name);
  return apiFetch(`/action-items/${actionItemId}/evidence/upload`, {
    method: "POST",
    headers: { "Content-Type": "application/pdf", "X-File-Name": encodeURIComponent(file.name), ...actorHeaders(actor) },
    body: file,
  });
}

export async function excludeEvidence(actionItemId: string, documentId: string, reason: string, actor: ActorContext): Promise<unknown> {
  if (USE_MOCK) return evidenceMock.exclude(actionItemId, documentId, reason);
  return post(`/action-items/${actionItemId}/evidence/${documentId}/exclude`, actor, { reason });
}

/** 제출 → 검증. 검증 실패도 정상 응답 안의 결과 (contracts §2) */
export async function submitEvidence(actionItemId: string, expected_row_version: number, actor: ActorContext): Promise<SubmissionResult> {
  if (USE_MOCK) return evidenceMock.submit(actionItemId, expected_row_version);
  return post(`/action-items/${actionItemId}/evidence/submit`, actor, { expected_row_version });
}

/**
 * 담당자 [제출] (2026-11-16, 테스터1 시나리오에서 발견 — F3): 이 건에 '수정 중'인 사람이 만든 오류(책임자 반려·QA Fail·문제 보고, OTHER)가
 * 있으면 먼저 '수정 완료(RECHECK)'로 바꾼 뒤 제출합니다. 사람이 만든 오류는 고쳤다는 표시를 사람이 해야 해서(contracts §4.3),
 * 표시 없이 제출하면 서버가 보완 중(COLLECTING)에 그대로 둡니다. 예전에는 Error 탭 제출만 이 표시를 해서, Action Item [증빙] 탭에서
 * 제출하면 계속 '보완 중'에 머물렀습니다. 어느 화면에서 제출하든 같은 결과가 되도록 한곳에 둡니다.
 */
export async function submitMarkingFixes(actionItemId: string, auditSessionId: string, actor: ActorContext): Promise<SubmissionResult> {
  const open = (await listTickets(auditSessionId, true)).items.filter(
    (t) => t.action_item_id === actionItemId && t.error_code === "OTHER" && t.status === "FIX_IN_PROGRESS",
  );
  for (const t of open) await changeTicketStatus(t, "RECHECK", actor, { reason: "보완 PDF 제출" });
  const fresh = await getEvidence(actionItemId);
  return submitEvidence(actionItemId, fresh.row_version, actor);
}

export async function listTickets(auditSessionId: string, openOnly: boolean): Promise<TicketPage> {
  if (USE_MOCK) return evidenceMock.listTickets(auditSessionId, openOnly);
  // 공용 apiList는 헤더를 받지 않아 apiFetch로 같은 목록 형식(limit·offset)을 직접 요청
  return apiFetch<TicketPage>(`/error-tickets?audit_session_id=${auditSessionId}&open_only=${openOnly}&limit=50&offset=0`, { headers: jsonActorHeaders() });
}

export async function changeTicketStatus(
  ticket: Ticket, to_status: ErrorTicketStatus, actor: ActorContext, extra: { reason?: string; assigned_department?: string } = {},
): Promise<Ticket> {
  if (USE_MOCK) return evidenceMock.changeTicket(ticket.id, to_status, ticket.row_version, extra.reason, extra.assigned_department);
  return post(`/error-tickets/${ticket.id}/status`, actor, { to_status, expected_row_version: ticket.row_version, ...extra });
}

/** 담당자 '문제 보고' → 담당자 단계 OTHER 티켓 (그 건의 담당자만, ASSIGNED·COLLECTING만, 사유 필수) */
export async function reportProblem(actionItemId: string, reason: string, actor: ActorContext, documentId?: string | null): Promise<Ticket> {
  if (USE_MOCK) return evidenceMock.reportProblem(actionItemId, reason, actor.actor_id, documentId ?? null);
  return post(`/action-items/${actionItemId}/error-tickets`, actor, { reason, document_id: documentId ?? null });
}

/** includeReady: 감사 대기(AUDIT_READY) 건도 함께 — 공개 승인 화면용 (2026-11-13) */
export async function getQaQueue(auditSessionId: string, includeReady = false): Promise<QaPage> {
  if (USE_MOCK) return evidenceMock.qaQueue(auditSessionId, includeReady);
  return apiFetch(`/audit-sessions/${auditSessionId}/qa-review${includeReady ? "?include_ready=true" : ""}`, { headers: jsonActorHeaders() });
}

export async function qaDecision(actionItemId: string, decision: "APPROVE" | "REJECT", actor: ActorContext, reason?: string): Promise<unknown> {
  if (USE_MOCK) return evidenceMock.qaDecision(actionItemId, decision, actor.actor_id, reason);
  return post(`/action-items/${actionItemId}/qa-decision`, actor, { decision, reason });
}

/** QA 검토 (2026-11-13 ADR-018): 책임자 승인 뒤 QA 승인(제출 증빙 공개 승인 → 일정 수립) 또는 Fail(사유 필수 → 담당자 보완) */
export async function qaCheck(actionItemId: string, decision: "APPROVE" | "REJECT", actor: ActorContext, reason?: string): Promise<unknown> {
  if (USE_MOCK) return evidenceMock.qaCheck(actionItemId, decision, actor.actor_id, reason);
  return post(`/action-items/${actionItemId}/qa-check`, actor, { decision, reason });
}

/** 공개 승인은 문서 버전(DocRef) 단위 — Action Item의 AUDIT_READY와 별개 (contracts §4.4) */
export async function approveRelease(auditSessionId: string, document: DocRef, actor: ActorContext): Promise<ReleaseApproval> {
  if (USE_MOCK) return evidenceMock.approveRelease(auditSessionId, document);
  return post(`/release-approvals`, actor, { audit_session_id: auditSessionId, document });
}

export async function revokeRelease(approvalId: string, reason: string, actor: ActorContext): Promise<ReleaseApproval> {
  if (USE_MOCK) return evidenceMock.revokeRelease(approvalId, reason);
  return post(`/release-approvals/${approvalId}/revoke`, actor, { reason });
}
