// Back Room — 공통 틀 + Action Item 목록 (담당: 유수환)
// 검색 패널(최윤지), 증빙·검증 패널(신예림)은 각 담당자가 BackRoomFrame의 슬롯에 넣습니다.
import { useEffect, useMemo, useState } from "react";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { ActionItemCard } from "@/features/action-items/ActionItemCard";
import { ReassignDialog } from "@/features/action-items/ReassignDialog";
import { reassignMode, sortForActor } from "@/features/action-items/cardLogic";
import { useActionItems } from "@/features/action-items/hooks";
import { usePeople } from "@/features/action-items/people";
import { EvidencePanel } from "@/features/evidence/EvidencePanel";
import { PrecheckedSearchPanel } from "@/features/search/PrecheckedSearchPanel";
import { MOCK_SESSION } from "@/mocks";
import { useCurrentActorOption } from "@/app/actor";

/** 경과 시간 표시를 1분마다 다시 계산 */
function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(t);
  }, [intervalMs]);
  return now;
}

export function BackRoomPage() {
  const { data: items = [] } = useActionItems(MOCK_SESSION.audit_session_id);
  const { data: people = [] } = usePeople();
  const [actionItemId, setActionItemId] = useState<string | null>(null);
  const [reassignId, setReassignId] = useState<string | null>(null);
  const selected = items.find((i) => i.id === actionItemId);
  // [MOCK] 상단 시연용 역할 전환에서 고른 사람·역할 (실제 로그인 아님)
  const { actor } = useCurrentActorOption();
  const now = useNow();
  // 내 담당 → 그 밖 → 배정 전 (2026-11-09 결정)
  const ordered = useMemo(() => sortForActor(items, actor), [items, actor]);
  const reassignItem = items.find((i) => i.id === reassignId);
  const reassignItemMode = reassignItem ? reassignMode(reassignItem, actor) : null;

  return (
    <>
      <BackRoomFrame
        context={{
          audit_session_id: MOCK_SESSION.audit_session_id,
          department_code: selected?.department_codes[0] ?? null,
          action_item_id: actionItemId,
          actor,
        }}
        actionList={
          <div className="space-y-2 p-3">
            {ordered.map((i) => (
              <ActionItemCard
                key={i.id}
                item={i}
                selected={i.id === actionItemId}
                onClick={() => setActionItemId(i.id)}
                people={people}
                me={actor}
                now={now}
                onReassign={() => setReassignId(i.id)}
              />
            ))}
          </div>
        }
        searchPanel={<PrecheckedSearchPanel actionItem={selected} />}
        evidencePanel={<EvidencePanel />}
      />
      {reassignItem && reassignItemMode && (
        <ReassignDialog item={reassignItem} people={people} mode={reassignItemMode} onClose={() => setReassignId(null)} />
      )}
    </>
  );
}
