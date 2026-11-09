import { API_PREFIX } from "@/shared/api/client";
import type { ActorContext, DocRef } from "@/shared/contracts";
import type { ResolvePdf } from "./PdfEvidenceViewer";
import { hasCompleteDocRef, nonBlank } from "./docRef";

const BASE = import.meta.env.VITE_API_BASE_URL ?? "";

/** #62 internal viewing only: never use this endpoint for Front Room presentation.
 * Snapshot the Context actor; do not invent/fallback to a more privileged user. */
export function createInternalPdfResolver(actionItemId: string | null, actor: ActorContext): ResolvePdf {
  const { actor_id, role, department_code } = actor;
  return async (document, signal) => {
    if (!hasCompleteDocRef(document) || !nonBlank(actionItemId) || !nonBlank(actor_id) || !nonBlank(role)) {
      return { status: "invalid-request" };
    }
    const ref: DocRef = { ...document };
    const query = new URLSearchParams({ action_item_id: actionItemId, version: ref.version, sha256: ref.sha256 });
    const headers: Record<string, string> = { Accept: "application/pdf", "X-Actor-Id": actor_id, "X-Actor-Role": role };
    if (department_code) headers["X-Actor-Department"] = department_code;
    const response = await fetch(`${BASE}${API_PREFIX}/documents/${encodeURIComponent(ref.document_id)}/file?${query}`, {
      method: "GET", headers, signal, cache: "no-store", redirect: "error",
    });
    // Do not decode or display backend error bodies (filenames/paths/reasons may be sensitive).
    if (response.status === 401) return { status: "unauthorized" };
    if (response.status === 403) return { status: "forbidden" };
    if (response.status === 404) return { status: "not-found" };
    if (response.status === 409) return { status: "conflict" };
    if (response.status === 503) return { status: "unavailable" };
    if (response.status === 422) return { status: "invalid-request" };
    if (response.status !== 200 || response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/pdf") {
      return { status: "error" };
    }
    const blob = await response.blob();
    return { status: "allowed", document: ref, source: { kind: "blob", blob } };
  };
}
