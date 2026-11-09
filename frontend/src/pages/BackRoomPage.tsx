// Back Room — 공통 틀 + Action Item 목록 (담당: 유수환)
// 검색 패널(최윤지), 증빙·검증 패널(신예림)은 각 담당자가 BackRoomFrame의 슬롯에 넣습니다.
import { useState } from "react";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { ActionItemCard } from "@/features/action-items/ActionItemCard";
import { useActionItems, usePeople } from "@/features/action-items/hooks";
import { EvidencePanel } from "@/features/evidence/EvidencePanel";
import { PrecheckedSearchPanel } from "@/features/search/PrecheckedSearchPanel";
import { MOCK_SESSION } from "@/mocks";
import { useCurrentActorOption } from "@/app/actor";

export function BackRoomPage() {
  const { data: items = [] } = useActionItems(MOCK_SESSION.audit_session_id);
  const { data: people = [] } = usePeople();
  const [actionItemId, setActionItemId] = useState<string | null>(null);
  const selected = items.find((i) => i.id === actionItemId);
  // [MOCK] 상단 시연용 역할 전환에서 고른 사람·역할 (실제 로그인 아님)
  const { actor } = useCurrentActorOption();

  return (
    <BackRoomFrame
      context={{
        audit_session_id: MOCK_SESSION.audit_session_id,
        department_code: selected?.department_codes[0] ?? null,
        action_item_id: actionItemId,
        actor,
      }}
      actionList={
        <div className="space-y-2 p-3">
          {items.map((i) => (
            <ActionItemCard key={i.id} item={i} selected={i.id === actionItemId} onClick={() => setActionItemId(i.id)} actor={actor} showSla people={people} />
          ))}
        </div>
      }
      searchPanel={<PrecheckedSearchPanel actionItem={selected} />}
      evidencePanel={<EvidencePanel />}
    />
  );
}
