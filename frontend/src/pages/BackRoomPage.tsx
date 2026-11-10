// Back Room — 공통 틀 + Action Item 목록 (담당: 유수환)
// 검색 패널(최윤지), 증빙·검증 패널(신예림)은 각 담당자가 BackRoomFrame의 슬롯에 넣습니다.
import { useEffect, useMemo, useState } from "react";
import { useNow } from "@/features/action-items/useNow";
import { useSearchParams } from "react-router-dom";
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

export function BackRoomPage() {
  const { data: items = [], isSuccess: itemsLoaded } = useActionItems(MOCK_SESSION.audit_session_id);
  const { data: people = [] } = usePeople();
  // Command Center에서 행을 누르면 /back-room?item=<id>로 와서 그 건이 선택됨
  const [params, setParams] = useSearchParams();
  const linked = params.get("item");
  const [actionItemId, setActionItemId] = useState<string | null>(linked);
  useEffect(() => {
    if (linked) setActionItemId(linked);
  }, [linked]);
  const [reassignId, setReassignId] = useState<string | null>(null);
  // URL·선택 값은 **이 감사 세션 목록에 있는 건일 때만** 씁니다. 다른 세션 건·없는 건·잘못된 값은 검색·증빙 패널에 넘기지 않음
  const selected = items.find((i) => i.id === actionItemId);
  const selectedId = selected?.id ?? null;
  const badLink = itemsLoaded && linked !== null && !items.some((i) => i.id === linked);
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
          action_item_id: selectedId,
          actor,
        }}
        actionList={
          <div className="space-y-2 p-3">
            {badLink && (
              <div role="alert" className="rounded-md bg-amber-soft px-3 py-2 text-xs text-amber">
                링크의 Action Item을 이 감사 세션에서 찾을 수 없습니다. 목록에서 다시 골라 주세요.
                <button className="ml-2 underline" onClick={() => setParams({}, { replace: true })}>
                  링크 지우기
                </button>
              </div>
            )}
            {ordered.map((i) => (
              <ActionItemCard
                key={i.id}
                item={i}
                selected={i.id === selectedId}
                onClick={() => {
                  setActionItemId(i.id);
                  if (linked) setParams({}, { replace: true }); // 링크로 온 뒤 다른 건을 고르면 URL도 비움
                }}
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
