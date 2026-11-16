// POST /api/v1/search/answer client (PROPOSED, contracts §5-J). 담당: 최윤지.
// Types stay in this feature folder until the team agrees to move them into shared/contracts (common file).
// Untrusted JSON is validated before rendering: hits use the existing /search verifier, every citation must point to
// a DocRef inside the same Top5, and route/status combinations must be consistent.
import { jsonActorHeaders } from "@/app/actor";
import { apiFetch } from "@/shared/api/client";
import type { ActorContext, DocRef, SearchHit, SearchRequest } from "@/shared/contracts";
import { hasCompleteDocRef } from "@/features/pdf-viewer/docRef";
import { verifySearchResponse } from "./searchApi";

export type SearchRoute = "DOCUMENT_SEARCH" | "EVIDENCE_ANSWER";
export type AnswerStatus = "NOT_REQUESTED" | "ANSWERED" | "NO_EVIDENCE" | "UNAVAILABLE";

export interface AnswerCitation {
  citation_id: string;
  document: DocRef;
  title: string;
  page: number;
  section_path: string | null;
  quote: string; // verbatim excerpt of the cited page, never generated
}

export interface AnswerClaim {
  statement: string;
  citation_id: string;
}

export interface SearchAnswerResponse {
  action_item_id: string;
  route: SearchRoute;
  route_source: "jev" | "fallback" | "disabled";
  hits: SearchHit[];
  answer_status: AnswerStatus;
  answer_reason: string | null;
  grounded_answer: string | null;
  claims: AnswerClaim[];
  citations: AnswerCitation[];
  notice: string;
}

const ROUTES = new Set(["DOCUMENT_SEARCH", "EVIDENCE_ANSWER"]);
const SOURCES = new Set(["jev", "fallback", "disabled"]);
const STATUSES = new Set(["NOT_REQUESTED", "ANSWERED", "NO_EVIDENCE", "UNAVAILABLE"]);
const refKey = (d: DocRef) => JSON.stringify([d.document_id, d.version, d.sha256]);

export function verifyAnswerResponse(value: unknown, actionItemId: string): SearchAnswerResponse {
  const r = value as SearchAnswerResponse | null;
  if (!r || typeof r !== "object" || !ROUTES.has(r.route) || !SOURCES.has(r.route_source)
    || !STATUSES.has(r.answer_status) || !Array.isArray(r.claims) || !Array.isArray(r.citations)
    || typeof r.notice !== "string") throw new Error("Invalid answer response");
  verifySearchResponse({ action_item_id: r.action_item_id, hits: r.hits }, actionItemId);
  if (r.route === "DOCUMENT_SEARCH" && r.answer_status !== "NOT_REQUESTED") throw new Error("Invalid answer status");
  if (r.route === "EVIDENCE_ANSWER" && r.answer_status === "NOT_REQUESTED") throw new Error("Invalid answer status");
  if (r.answer_status !== "ANSWERED") {
    if (r.grounded_answer !== null || r.claims.length || r.citations.length) throw new Error("Unexpected answer");
    return r;
  }
  const inTop5 = new Set(r.hits.map((h) => refKey(h.document)));
  const ids = new Set<string>();
  if (typeof r.grounded_answer !== "string" || !r.grounded_answer.trim() || !r.claims.length || !r.citations.length)
    throw new Error("Invalid grounded answer");
  r.citations.forEach((c) => {
    if (!c || typeof c.citation_id !== "string" || !c.citation_id.trim() || ids.has(c.citation_id) || !hasCompleteDocRef(c.document)
      || !inTop5.has(refKey(c.document)) || typeof c.title !== "string" || !Number.isSafeInteger(c.page) || c.page < 1
      || !(c.section_path === null || typeof c.section_path === "string")
      || typeof c.quote !== "string" || !c.quote.trim()) throw new Error("Invalid citation");
    ids.add(c.citation_id);
  });
  r.claims.forEach((c) => {
    if (!c || typeof c.statement !== "string" || !c.statement.trim() || !ids.has(c.citation_id))
      throw new Error("Invalid claim");
  });
  return r;
}

/** Search is mandatory; optional summary failures must not discard valid hits.
 * Strict contract verifier above stays available. Only original claim/citation
 * pairs that pass it individually may survive this presentation boundary.
 */
export function verifyOptionalAnswerResponse(value: unknown, actionItemId: string): SearchAnswerResponse {
  const base = verifySearchResponse(value, actionItemId);
  const raw = value as SearchAnswerResponse;
  if (!ROUTES.has(raw.route) || !SOURCES.has(raw.route_source)) throw new Error('Invalid search route');
  try { return verifyAnswerResponse(value, actionItemId); } catch { /* isolate optional output below */ }
  const fallback: SearchAnswerResponse = { ...raw, ...base,
    answer_status: raw.route === 'DOCUMENT_SEARCH' ? 'NOT_REQUESTED' : 'UNAVAILABLE',
    answer_reason: 'OPTIONAL_ANSWER_INVALID', grounded_answer: null, claims: [], citations: [],
    notice: typeof raw.notice === 'string' ? raw.notice : '' };
  if (raw.route !== 'EVIDENCE_ANSWER' || raw.answer_status !== 'ANSWERED'
    || !Array.isArray(raw.claims) || !Array.isArray(raw.citations)) return fallback;
  const ids = new Map<string, AnswerCitation[]>();
  for (const citation of raw.citations) {
    if (!citation || typeof citation.citation_id !== 'string') continue;
    ids.set(citation.citation_id, [...(ids.get(citation.citation_id) ?? []), citation]);
  }
  const claims: AnswerClaim[] = [];
  const citations = new Map<string, AnswerCitation>();
  for (const claim of raw.claims) {
    if (!claim || typeof claim.statement !== 'string' || typeof claim.citation_id !== 'string') continue;
    const matches = ids.get(claim.citation_id);
    if (matches?.length !== 1) continue;
    const citation = matches[0];
    try {
      verifyAnswerResponse({ ...fallback, answer_status: 'ANSWERED', grounded_answer: claim.statement,
        claims: [claim], citations: [citation] }, actionItemId);
      claims.push(claim); citations.set(citation.citation_id, citation);
    } catch { /* omit summary and source together; keep other verified pairs */ }
  }
  return claims.length ? verifyAnswerResponse({ ...fallback, answer_status: 'ANSWERED', answer_reason: null,
    grounded_answer: claims.map((claim) => claim.statement).join('\n'), claims, citations: [...citations.values()] }, actionItemId) : fallback;
}

export async function searchWithAnswer(request: SearchRequest, actor: ActorContext, signal: AbortSignal) {
  const { audit_session_id, action_item_id, query_text } = request;
  const response = await apiFetch<unknown>("/search/answer", {
    method: "POST", headers: jsonActorHeaders(actor), signal, cache: "no-store",
    body: JSON.stringify({ audit_session_id, action_item_id, query_text, top_k: 5 }),
  });
  return verifyOptionalAnswerResponse(response, action_item_id);
}

/** Opt-in until the team agrees on contracts §0-3 / §5-J. Default off: the Back Room search is unchanged. */
export const EVIDENCE_ANSWER_UI = import.meta.env.VITE_EVIDENCE_ANSWER === "true";
