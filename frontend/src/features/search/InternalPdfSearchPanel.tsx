import { useMemo } from "react";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { createInternalPdfResolver } from "@/features/pdf-viewer/internalPdfApi";
import type { ActionItem } from "@/shared/contracts";
import { SearchPanel } from "./SearchPanel";
import type { PrecheckDocuments } from "./precheckApi";

/** Search and internal PDF viewing use the server API and the same Context actor. */
export function InternalPdfSearchPanel({ actionItem, precheck, answer }: { actionItem?: ActionItem; precheck?: PrecheckDocuments; answer?: boolean }) {
  const { action_item_id, actor } = useBackRoomContext();
  const { actor_id, role, department_code } = actor;
  const resolvePdf = useMemo(() => createInternalPdfResolver(action_item_id, { actor_id, role, department_code }),
    [action_item_id, actor_id, role, department_code]);
  return <div className="space-y-2">
    <p className="px-3 pt-3 text-xs text-muted">PDF는 내부 열람 API에서 권한·버전·해시를 확인한 뒤 엽니다.</p>
    <SearchPanel actionItem={actionItem} resolvePdf={resolvePdf} precheck={precheck} answer={answer} />
  </div>;
}
