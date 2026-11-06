import { jsonActorHeaders } from "@/app/actor";
import { apiFetch } from "@/shared/api/client";
import type { ActorContext, DocRef } from "@/shared/contracts";
import type { Finding } from "@/features/evidence/types";
import { hasCompleteDocRef, nonBlank } from "@/features/pdf-viewer/docRef";

// Mirrors the merged #74 PrecheckIn / PrecheckResult, docs/evidence.md.
export interface DocumentPrecheck {
  document: DocRef;
  verdict: "BLOCKING" | "WARNING" | "CLEAR";
  findings: Finding[];
}
export interface PrecheckResponse {
  action_item_id: string;
  final: false;
  rule_set_version: string;
  context_check_status: "RUN" | "NOT_CONNECTED";
  checked_at: string;
  results: DocumentPrecheck[];
}
export type PrecheckDocuments = (documents: DocRef[], signal: AbortSignal) => Promise<PrecheckResponse>;
export const docRefKey = (ref: DocRef) => JSON.stringify([ref.document_id, ref.version, ref.sha256]);

/** Refuse incomplete/mismatched responses rather than presenting a false CLEAR. */
export function verifyPrecheckResponse(value: PrecheckResponse, actionItemId: string, documents: DocRef[]) {
  if (!value || value.action_item_id !== actionItemId || value.final !== false || !nonBlank(value.rule_set_version)
    || !nonBlank(value.checked_at) || !["RUN", "NOT_CONNECTED"].includes(value.context_check_status)
    || !Array.isArray(value.results) || value.results.length !== documents.length) throw new Error("Invalid precheck response");
  const pending = new Set(documents.map(docRefKey));
  for (const result of value.results) {
    if (!result || !hasCompleteDocRef(result.document) || !pending.delete(docRefKey(result.document))
      || !["BLOCKING", "WARNING", "CLEAR"].includes(result.verdict) || !Array.isArray(result.findings)) throw new Error("Invalid precheck result");
    for (const finding of result.findings) {
      if (!finding || !["BLOCKING", "WARNING"].includes(finding.severity) || !nonBlank(finding.rule_id)
        || !nonBlank(finding.error_code) || typeof finding.message !== "string"
        || (finding.document !== null && !hasCompleteDocRef(finding.document))) throw new Error("Invalid precheck finding");
    }
  }
  return value;
}

export function createPrecheck(actionItemId: string | null, actor: ActorContext): PrecheckDocuments {
  const { actor_id, role, department_code } = actor;
  return async (documents, signal) => {
    if (!nonBlank(actionItemId) || !nonBlank(actor_id) || !nonBlank(role) || documents.length < 1 || documents.length > 5
      || !documents.every(hasCompleteDocRef) || new Set(documents.map(docRefKey)).size !== documents.length) throw new Error("Invalid precheck request");
    // Only contract fields; do not spread search hits (scores/rank/title are forbidden).
    const refs = documents.map(({ document_id, version, sha256 }) => ({ document_id, version, sha256 }));
    const response = await apiFetch<PrecheckResponse>(`/action-items/${encodeURIComponent(actionItemId)}/evidence/precheck`, {
      method: "POST", signal, cache: "no-store",
      // apiFetch's ...init replaces its default headers, so include Content-Type explicitly.
      headers: jsonActorHeaders({ actor_id, role, department_code }),
      body: JSON.stringify({ documents: refs }),
    });
    return verifyPrecheckResponse(response, actionItemId, refs);
  };
}
