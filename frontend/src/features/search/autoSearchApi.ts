// POST /api/v1/action-items/{action_item_id}/auto-search client (PROPOSED, contracts §5-K). 담당: 최윤지.
// The client sends NO query text: the server searches with the Action Item's stored request_text and scope.
// The response is the /search/answer shape (§5-J) plus query_source, request_text, scope, gate_warnings and
// hits[].section_path. Untrusted JSON is validated with verifyAnswerResponse (same rules as /search/answer) and the
// auto-search fields are checked on top. Errors are NOT translated: a validation-gate refusal stays an ApiError
// (409 INVALID_STATE_TRANSITION, details.reason = "AUTO_SEARCH_BLOCKED", details.findings / details.warnings) so the
// caller decides how to fall back. An aborted request rejects with the fetch AbortError.
import { jsonActorHeaders } from "@/app/actor";
import { apiFetch } from "@/shared/api/client";
import type { ActorContext, SearchHit } from "@/shared/contracts";
import { verifyAnswerResponse, verifyOptionalAnswerResponse, type SearchAnswerResponse } from "./answerApi";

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

/** Full /auto-search body. Assignable to SearchAnswerResponse (what autoSearch() is typed to return). */
export interface AutoSearchResponse extends Omit<SearchAnswerResponse, "hits"> {
  query_source: "REQUEST_TEXT";
  request_text: string;
  scope: AutoSearchScope;
  gate_warnings: GateFinding[];
  hits: AutoSearchHit[];
}

const SCOPE_FIELDS = ["product_code", "lot_code", "change_number"] as const;
const nullableString = (v: unknown) => v === null || typeof v === "string";

function isFinding(f: unknown): f is GateFinding {
  const x = f as GateFinding | null;
  return !!x && typeof x.code === "string" && typeof x.severity === "string" && nullableString(x.field)
    && typeof x.message === "string";
}

export function verifyAutoSearchResponse(value: unknown, actionItemId: string, optionalAnswer = false): AutoSearchResponse {
  const r = (optionalAnswer ? verifyOptionalAnswerResponse : verifyAnswerResponse)(value, actionItemId) as unknown as AutoSearchResponse;
  if (r.query_source !== "REQUEST_TEXT" || typeof r.request_text !== "string" || !r.request_text.trim())
    throw new Error("Invalid auto-search query source");
  const scope = r.scope as unknown as Record<string, unknown> | null;
  if (!scope || typeof scope !== "object" || !SCOPE_FIELDS.every((k) => k in scope && nullableString(scope[k])))
    throw new Error("Invalid auto-search scope");
  if (!Array.isArray(r.gate_warnings) || !r.gate_warnings.every(isFinding)
    || r.gate_warnings.some((f) => f.severity === "BLOCKING")) throw new Error("Invalid gate warnings");
  if (!r.hits.every((h) => nullableString(h.section_path))) throw new Error("Invalid search hit section");
  return r;
}

export async function autoSearch(actionItemId: string, auditSessionId: string, actor: ActorContext,
  signal: AbortSignal): Promise<SearchAnswerResponse> {
  const response = await apiFetch<unknown>(`/action-items/${encodeURIComponent(actionItemId)}/auto-search`, {
    method: "POST", headers: jsonActorHeaders(actor), signal, cache: "no-store",
    body: JSON.stringify({ audit_session_id: auditSessionId }),
  });
  return verifyAutoSearchResponse(response, actionItemId, true);
}
