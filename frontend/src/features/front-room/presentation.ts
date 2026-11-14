// Front Room 문서 제시 (화면: 유수환 / API 제공: 신예림, contracts §5-G, release-gate.md §6)
// 감독관에게 PDF를 보여주는 것은 외부 공개입니다. 화면은 Release Gate를 직접 부르지 않고,
// 요청마다 Gate를 다시 판정하는 '문서 제시' API만 부릅니다. 판정을 화면에서 흉내 내지 않습니다.
import { API_PREFIX } from "@/shared/api/client";
import type { ActorContext, ApiErrorBody, DocRef } from "@/shared/contracts";
import type { PdfAccessResult, ResolvePdf } from "@/features/pdf-viewer/PdfEvidenceViewer";
import { actorHeaders } from "@/app/actor";

const BASE = import.meta.env.VITE_API_BASE_URL ?? "";


export interface PresentationScope {
  auditSessionId: string;
  actionItemId: string;
  actor: ActorContext;
}

/** GET /api/v1/document-presentations/{document_id}/file?audit_session_id=&action_item_id=&version=&sha256= (경로 PROPOSED) */
export function presentationPath(scope: PresentationScope, ref: DocRef): string {
  const q = new URLSearchParams({
    audit_session_id: scope.auditSessionId,
    action_item_id: scope.actionItemId,
    version: ref.version,
    sha256: ref.sha256,
  });
  return `${API_PREFIX}/document-presentations/${encodeURIComponent(ref.document_id)}/file?${q}`;
}

/** 막힌 이유 (서버 details.reason, 없으면 error.code). 화면 안내에만 씁니다. */
export interface PresentationBlock {
  status: number;
  reason: string;
}

const REASON_TEXT: Record<string, string> = {
  // 감사 대기(책임자 검토 통과) ≠ 공개 승인. 문서마다 QA가 Back Room '공개 승인'을 눌러야 감사관에게 보여 줄 수 있음 (contracts §4.4)
  NOT_APPROVED: "QA 승인 대기 — 책임자 확인은 끝났고, QA가 Back Room QA Review에서 [제출](QA 승인)하면 제시할 수 있습니다.",
  APPROVAL_REVOKED: "공개 승인이 무효화된 문서라 제시할 수 없습니다.",
  VERSION_MISMATCH: "공개 승인된 버전과 다른 버전입니다. 승인된 버전을 확인하세요.",
  HASH_MISMATCH: "파일이 등록된 해시와 다릅니다. 제시하지 말고 QA에 알리세요.",
  ACL_DENIED: "이 문서를 제시할 권한이 없습니다.",
  NOT_SUBMITTED_EVIDENCE: "이 Action Item에 제출된 증빙이 아닙니다. 다른 문서는 새 감사 요청으로 처리하세요.",
  INVALID_STATE_TRANSITION: "아직 감사 대기(AUDIT_READY) 전인 Action Item입니다.",
  ACCESS_DENIED: "제시 권한이 없습니다. 요청 주체(역할)를 확인하세요.",
  FILE_UNAVAILABLE: "파일 저장소에 연결되지 않았습니다.",
  FILE_STORE_NOT_CONFIGURED: "서버에 파일 저장 위치가 설정되지 않았습니다 (DOCUMENT_STORAGE_PATH).",
  NOT_FOUND: "문서 또는 Action Item을 찾을 수 없습니다.",
  NOT_PDF: "서버가 PDF가 아닌 응답을 보냈습니다.",
  NETWORK_ERROR: "서버에 연결할 수 없습니다.",
};

/** 오류가 아니라 '아직 기다리는 중'인 사유 — 화면에서 빨간 경고 대신 안내로 보여 줍니다 */
export const isWaitingBlock = (block: PresentationBlock) => block.reason === "NOT_APPROVED";

export function blockMessage(block: PresentationBlock): string {
  return REASON_TEXT[block.reason] ?? `제시할 수 없습니다 (${block.reason}).`;
}

function toViewerStatus(httpStatus: number): Exclude<PdfAccessResult["status"], "allowed"> {
  if (httpStatus === 404) return "not-found";
  if (httpStatus === 403 || httpStatus === 409) return "forbidden"; // 409: AUDIT_READY 전, 전송 직전 해시 불일치
  return "unavailable"; // 503 파일 저장소 등
}

async function readBlock(res: Response): Promise<PresentationBlock> {
  const body = (await res.json().catch(() => null)) as ApiErrorBody | null;
  const reason = body?.error.details?.reason;
  return { status: res.status, reason: typeof reason === "string" ? reason : body?.error.code ?? `HTTP_${res.status}` };
}

/**
 * PDF 뷰어(최윤지 PdfEvidenceViewer)에 꽂는 resolver. 뷰어는 'PDF 열기'를 눌렀을 때만 이 함수를 부르므로,
 * 화면을 열기만 해서 DOCUMENT_PRESENTED가 기록되지는 않습니다.
 * onBlock: 막힌 이유를 화면에 보여주기 위해 받음 (뷰어의 기본 안내는 이유를 구분하지 않음). 허용되면 null.
 */
export function createPresentationResolver(
  scope: PresentationScope,
  onBlock: (block: PresentationBlock | null) => void,
  fetchImpl: typeof fetch = (...args) => fetch(...args),
): ResolvePdf {
  return async (document, signal) => {
    let res: Response;
    try {
      res = await fetchImpl(`${BASE}${presentationPath(scope, document)}`, { headers: actorHeaders(scope.actor), signal });
    } catch (e) {
      if ((e as Error)?.name === "AbortError") throw e;
      onBlock({ status: 0, reason: "NETWORK_ERROR" });
      return { status: "unavailable" };
    }
    if (!res.ok) {
      onBlock(await readBlock(res));
      return { status: toViewerStatus(res.status) };
    }
    const type = res.headers.get("content-type") ?? "";
    if (!type.toLowerCase().startsWith("application/pdf")) {
      onBlock({ status: res.status, reason: "NOT_PDF" });
      return { status: "unavailable" };
    }
    const raw = await res.blob();
    onBlock(null);
    return { status: "allowed", document, source: { kind: "blob", blob: raw.type === "application/pdf" ? raw : new Blob([raw], { type: "application/pdf" }) } };
  };
}
