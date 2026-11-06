// Back Room 공통 틀 (담당: 유수환). 패널 내용은 각 담당자가 만듭니다.
//  - searchPanel  : 최윤지 (검색 결과·PDF 열람) — "후보로 보내기" → addCandidate
//  - evidencePanel: 신예림 (증빙 선택·제출, Rule Engine 결과, Error List & QA Review) — candidates 읽기
import { useCallback, useMemo, useState, type ReactNode } from "react";
import { Card, CardHeader } from "@/shared/ui/card";
import type { BackRoomPanelContext, DocRef, EvidenceCandidate } from "@/shared/contracts";
import { BackRoomContext, withCandidate, withoutCandidate, type BackRoomFrameValue } from "./BackRoomContext";

interface Props {
  context: BackRoomPanelContext;
  actionList: ReactNode;
  searchPanel?: ReactNode;
  evidencePanel?: ReactNode;
}

function Slot({ title, owner, children }: { title: string; owner: string; children?: ReactNode }) {
  return (
    <Card className="flex min-h-0 flex-col">
      <CardHeader title={title} extra={<span className="text-xs text-muted">담당 {owner}</span>} />
      <div className="min-h-0 flex-1 overflow-auto">
        {children ?? <div className="grid h-full min-h-40 place-items-center p-6 text-sm text-muted">패널 미구현 — {owner} 작업 영역</div>}
      </div>
    </Card>
  );
}

export function BackRoomFrame({ context, actionList, searchPanel, evidencePanel }: Props) {
  // 후보는 지금 Action Item의 것만 보관 (합의 ④: Action Item이 바뀌면 목록을 비움)
  const [store, setStore] = useState<{ actionItemId: string | null; list: EvidenceCandidate[] }>({ actionItemId: null, list: [] });
  const current = context.action_item_id;

  // Action Item이 바뀌면 그 자리에서 목록을 **지움** (숨기기만 하면 돌아왔을 때 예전 후보가 다시 보임).
  // 렌더 중 상태 조정 — React 권장 패턴 (prop이 바뀔 때 state 초기화)
  if (store.actionItemId !== current) {
    setStore({ actionItemId: current, list: [] });
  }
  const candidates = store.actionItemId === current ? store.list : [];

  const addCandidate = useCallback(
    (c: EvidenceCandidate) => {
      if (!current) return false;
      const next = withCandidate(store.list, c);
      if (next === store.list) return false; // 같은 DocRef (합의 ②)
      setStore({ actionItemId: current, list: next });
      return true;
    },
    [current, store.list],
  );

  const removeCandidate = useCallback(
    (doc: DocRef) => setStore((s) => ({ ...s, list: withoutCandidate(s.list, doc) })),
    [],
  );

  const value = useMemo<BackRoomFrameValue>(
    () => ({ ...context, candidates, addCandidate, removeCandidate }),
    [context, candidates, addCandidate, removeCandidate],
  );

  return (
    <BackRoomContext.Provider value={value}>
      <div className="grid h-full grid-cols-[minmax(260px,1fr)_1.3fr_1.3fr] gap-4">
        <Slot title="Action Item" owner="유수환">{actionList}</Slot>
        <Slot title="검색 결과" owner="최윤지">{searchPanel}</Slot>
        <Slot title="증빙 · 검증" owner="신예림">{evidencePanel}</Slot>
      </div>
    </BackRoomContext.Provider>
  );
}
