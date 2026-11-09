import { jsonActorHeaders } from "@/app/actor";
import { apiFetch } from "@/shared/api/client";
import type { ActorContext, SearchRequest, SearchResponse } from "@/shared/contracts";
import { hasCompleteDocRef } from "@/features/pdf-viewer/docRef";

/** Validate untrusted JSON before rendering or passing a DocRef to another panel. */
export function verifySearchResponse(value: unknown, actionItemId: string): SearchResponse {
  const response = value as SearchResponse | null;
  if (!response || response.action_item_id !== actionItemId || !Array.isArray(response.hits)
    || response.hits.length > 5) throw new Error("Invalid search response");
  const refs = new Set<string>();
  response.hits.forEach((hit, index) => {
    if (!hit || !hasCompleteDocRef(hit.document) || typeof hit.title !== "string" || !hit.title.trim()
      || typeof hit.snippet !== "string" || !Number.isSafeInteger(hit.page) || hit.page < 1
      || typeof hit.relevance_score !== "number" || !Number.isFinite(hit.relevance_score)
      || hit.rank !== index + 1) throw new Error("Invalid search hit");
    const key = JSON.stringify([hit.document.document_id, hit.document.version, hit.document.sha256]);
    if (refs.has(key)) throw new Error("Duplicate search hit");
    refs.add(key);
  });
  return response;
}

export async function searchDocuments(request: SearchRequest, actor: ActorContext, signal: AbortSignal) {
  // Product/Lot/change scope is loaded by the server from this real Action Item ID.
  // Unknown request fields are forbidden by SearchRequestIn.
  const { audit_session_id, action_item_id, query_text } = request;
  const response = await apiFetch<unknown>("/search", {
    method: "POST", headers: jsonActorHeaders(actor), signal, cache: "no-store",
    body: JSON.stringify({ audit_session_id, action_item_id, query_text, top_k: 5 }),
  });
  return verifySearchResponse(response, action_item_id).hits;
}
