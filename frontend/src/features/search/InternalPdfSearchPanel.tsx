import { useMemo } from "react";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { createInternalPdfResolver } from "@/features/pdf-viewer/internalPdfApi";
import type { ActionItem } from "@/shared/contracts";
import { SearchPanel } from "./SearchPanel";
import type { PrecheckDocuments } from "./precheckApi";

/** Existing Mock search UI, with only internal file viewing connected to #62. */
export function InternalPdfSearchPanel({ actionItem, precheck }: { actionItem?: ActionItem; precheck?: PrecheckDocuments }) {
  const { action_item_id, actor } = useBackRoomContext();
  const { actor_id, role, department_code } = actor;
  const resolvePdf = useMemo(() => createInternalPdfResolver(action_item_id, { actor_id, role, department_code }),
    [action_item_id, actor_id, role, department_code]);
  return <div className="space-y-2">
    <p className="px-3 pt-3 text-xs text-muted">검색 결과는 MOCK이며, PDF 열기는 실제 내부 파일 API를 호출합니다.</p>
    <SearchPanel actionItem={actionItem} resolvePdf={resolvePdf} precheck={precheck} />
  </div>;
}
