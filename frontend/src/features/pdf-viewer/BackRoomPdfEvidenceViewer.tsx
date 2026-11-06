import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { PdfEvidenceViewer, type PdfEvidence, type ResolvePdf } from "./PdfEvidenceViewer";

export interface BackRoomPdfSelection {
  actionItemId: string;
  evidence: PdfEvidence;
}

/** Search owner supplies the selection, file owner supplies the authorized resolver.
 * Does not select/submit evidence or mutate BackRoom Context. */
export function BackRoomPdfEvidenceViewer({ selection, resolvePdf }: {
  selection: BackRoomPdfSelection | null;
  resolvePdf?: ResolvePdf;
}) {
  const ctx = useBackRoomContext();
  const scope = JSON.stringify([ctx.audit_session_id, ctx.action_item_id, ctx.actor]);
  const evidence = ctx.action_item_id && selection?.actionItemId === ctx.action_item_id ? selection.evidence : null;
  return <PdfEvidenceViewer scopeKey={scope} evidence={evidence} resolvePdf={resolvePdf} />;
}
