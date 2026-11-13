import { useMemo } from "react";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import type { ActionItem } from "@/shared/contracts";
import { createPrecheck } from "./precheckApi";
import { InternalPdfSearchPanel } from "./InternalPdfSearchPanel";
import { EVIDENCE_ANSWER_UI } from "./answerApi";

/** The merged #74 endpoint performs advisory rules only; search remains unchanged. */
export function PrecheckedSearchPanel({ actionItem }: { actionItem?: ActionItem }) {
  const { action_item_id, actor } = useBackRoomContext();
  const { actor_id, role, department_code } = actor;
  const precheck = useMemo(() => createPrecheck(action_item_id, { actor_id, role, department_code }),
    [action_item_id, actor_id, role, department_code]);
  return <InternalPdfSearchPanel actionItem={actionItem} precheck={precheck} answer={EVIDENCE_ANSWER_UI} />;
}
