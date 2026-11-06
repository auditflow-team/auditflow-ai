import type { DocRef } from "@/shared/contracts";

export const nonBlank = (value: unknown): value is string => typeof value === "string" && value.trim().length > 0;

/** Presence/format validation only; ACL and file integrity are server responsibilities. */
export function hasCompleteDocRef(document: DocRef | null | undefined): document is DocRef {
  return !!document && nonBlank(document.document_id) && nonBlank(document.version)
    && typeof document.sha256 === "string" && /^[a-fA-F0-9]{64}$/.test(document.sha256);
}
