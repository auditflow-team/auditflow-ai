// POST /api/v1/action-items/{action_item_id}/auto-search client (PROPOSED, contracts §5-K). 담당: 최윤지.
// The client sends NO query text: the server searches with the Action Item's stored request_text and scope.
// The response is the /search/answer shape (§5-J) plus query_source, request_text, scope, gate_warnings and
// hits[].section_path. Untrusted JSON is validated with verifyAnswerResponse (same rules as /search/answer) and the
// auto-search fields are checked on top. Errors are NOT translated: a validation-gate refusal stays an ApiError
// (409 INVALID_STATE_TRANSITION, details.reason = "AUTO_SEARCH_BLOCKED", details.findings / details.warnings) so the
// caller decides how to fall back. An aborted request rejects with the fetch AbortError.
// (PROPOSED, backup/gpt-document-focus) document_focus: per Top-5 document, in the same order and DocRef as hits, the
// section the evidence actually sits in (server-derived) + one summary of that evidence; page only for opening the PDF.
// Empty when the feature is off / DOCUMENT_SEARCH. Section and summary only when ANSWERED. No quote is sent.
// Reference only — never an input to evidence selection, validation, QA or Release Gate.
import { jsonActorHeaders } from "@/app/actor";
import { apiFetch } from "@/shared/api/client";
import type { ActorContext, DocRef, SearchHit } from "@/shared/contracts";
import { verifyAnswerResponse, type SearchAnswerResponse } from "./answerApi";

export interface AutoSearchHit extends SearchHit {
  section_path: string | null;
}

export interface AutoSearchScope {
  product_code: string | null;
  lot_code: string | null;
  change_number: string | null;
}

export interface GateFinding {
  code: string;
  severity: string;
  field: string | null;
  message: string;
}

export type DocumentFocusStatus = "ANSWERED" | "NO_EVIDENCE" | "UNVERIFIED" | "UNAVAILABLE";

/** (v3) One source of a summary: the real section (null = document header) and the page of its evidence. */
export interface FocusSource {
  section_path: string | null;
  page: number;
}

/** (PROPOSED) One Top-5 document's section source + evidence summary. hits[i] and document_focus[i] are the same document.
 *  section_path null with status ANSWERED = the evidence is in the document header. */
export interface DocumentFocus {
  document: DocRef;
  status: DocumentFocusStatus;
  reason: string | null;
  section_path: string | null;
  page: number | null;
  summary: string | null;
  /** (v2.1) PARTIAL = the source section's evidence answers only part of the request. Older servers omit it. */
  answer_scope?: "FULL" | "PARTIAL" | null;
  /** (v3) every section the summary's evidence actually sits in (server-derived, document order). Older servers omit it. */
  sources?: FocusSource[];
}

/** Full /auto-search body. Assignable to SearchAnswerResponse. */
export interface AutoSearchResponse extends Omit<SearchAnswerResponse, "hits"> {
  query_source: "REQUEST_TEXT";
  request_text: string;
  scope: AutoSearchScope;
  gate_warnings: GateFinding[];
  hits: AutoSearchHit[];
  /** (PROPOSED) verifyAutoSearchResponse normalizes it to [] when the server omits it (older server) */
  document_focus?: DocumentFocus[];
}

const SCOPE_FIELDS = ["product_code", "lot_code", "change_number"] as const;
const nullableString = (v: unknown) => v === null || typeof v === "string";

function isFinding(f: unknown): f is GateFinding {
  const x = f as GateFinding | null;
  return !!x && typeof x.code === "string" && typeof x.severity === "string" && nullableString(x.field)
    && typeof x.message === "string";
}

const FOCUS_STATUS = new Set<string>(["ANSWERED", "NO_EVIDENCE", "UNVERIFIED", "UNAVAILABLE"]);
const sameDoc = (a: DocRef, b: DocRef) =>
  !!a && !!b && a.document_id === b.document_id && a.version === b.version && a.sha256 === b.sha256;
const nonEmpty = (v: unknown) => typeof v === "string" && v.trim().length > 0;
const isSource = (s: unknown) => {
  const x = s as FocusSource | null;
  return !!x && typeof x === "object" && nullableString(x.section_path) && Number.isSafeInteger(x.page) && x.page >= 1;
};

function isFocus(f: unknown, hit: SearchHit): f is DocumentFocus {
  const x = f as DocumentFocus | null;
  if (!x || typeof x !== "object" || !FOCUS_STATUS.has(x.status) || !sameDoc(x.document, hit.document)) return false;
  if (!nullableString(x.reason) || !nullableString(x.section_path) || !nullableString(x.summary)) return false;
  if (x.page !== null && !(Number.isSafeInteger(x.page) && x.page >= 1)) return false;
  // 검증 통과(ANSWERED)일 때만 요약·페이지가 있고, 그 외에는 소제목·요약이 없어야 함 (만들어 낸 출처를 보여 주지 않음)
  if (!(x.answer_scope === undefined || x.answer_scope === null || x.answer_scope === "FULL" || x.answer_scope === "PARTIAL"))
    return false;
  if (x.sources !== undefined) {
    if (!Array.isArray(x.sources) || !x.sources.every(isSource)) return false;
    if (x.status !== "ANSWERED" && x.sources.length) return false; // 검증 통과 전에는 출처를 만들어 보여 주지 않음
  }
  if (x.status === "ANSWERED") return nonEmpty(x.summary) && x.page !== null;
  return x.summary === null && x.section_path === null;
}

/** Absent → []. Present → either [] or exactly one entry per hit, same order and DocRef (no cross-document mixing). */
export function verifyDocumentFocus(value: unknown, hits: SearchHit[]): DocumentFocus[] {
  if (value === undefined) return [];
  if (!Array.isArray(value)) throw new Error("Invalid document focus");
  if (!value.length) return [];
  if (value.length !== hits.length || !value.every((f, i) => isFocus(f, hits[i]))) throw new Error("Invalid document focus");
  return value as DocumentFocus[];
}

export function verifyAutoSearchResponse(value: unknown, actionItemId: string): AutoSearchResponse {
  const r = verifyAnswerResponse(value, actionItemId) as unknown as AutoSearchResponse;
  if (r.query_source !== "REQUEST_TEXT" || typeof r.request_text !== "string" || !r.request_text.trim())
    throw new Error("Invalid auto-search query source");
  const scope = r.scope as unknown as Record<string, unknown> | null;
  if (!scope || typeof scope !== "object" || !SCOPE_FIELDS.every((k) => k in scope && nullableString(scope[k])))
    throw new Error("Invalid auto-search scope");
  if (!Array.isArray(r.gate_warnings) || !r.gate_warnings.every(isFinding)
    || r.gate_warnings.some((f) => f.severity === "BLOCKING")) throw new Error("Invalid gate warnings");
  if (!r.hits.every((h) => nullableString(h.section_path))) throw new Error("Invalid search hit section");
  r.document_focus = verifyDocumentFocus((value as { document_focus?: unknown }).document_focus, r.hits);
  return r;
}

export async function autoSearch(actionItemId: string, auditSessionId: string, actor: ActorContext,
  signal: AbortSignal): Promise<AutoSearchResponse> {
  const response = await apiFetch<unknown>(`/action-items/${encodeURIComponent(actionItemId)}/auto-search`, {
    method: "POST", headers: jsonActorHeaders(actor), signal, cache: "no-store",
    body: JSON.stringify({ audit_session_id: auditSessionId }),
  });
  return verifyAutoSearchResponse(response, actionItemId);
}
