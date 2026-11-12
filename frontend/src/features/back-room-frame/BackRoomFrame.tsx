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

/**
 * 후보 보관 + 패널 공통 값(BackRoomContext)만 제공합니다. 화면 배치는 호출하는 쪽이 정합니다.
 * Back Room 페이지(통합 목록 + 작업 창, 2026-11-11)가 쓰고, BackRoomFrame(3칸 배치)도 이것을 씁니다.
 */
export function BackRoomProvider({ context, children }: { context: BackRoomPanelContext; children: ReactNode }) {
  // 후보는 지금 Action Item·지금 요청 주체의 것만 보관 (합의 ④: Action Item이 바뀌면 목록을 비움).
  // 세션·역할이 바뀌어도 비웁니다 — 이전 사람이 고른 후보가 다음 사람 화면에 남지 않게.
  const [store, setStore] = useState<{ scope: string | null; list: EvidenceCandidate[] }>({ scope: null, list: [] });
  const current = context.action_item_id;
  const scope = current ? [context.audit_session_id, context.actor.actor_id, context.actor.role, current].join("|") : null;

  // 범위가 바뀌면 그 자리에서 목록을 **지움** (숨기기만 하면 돌아왔을 때 예전 후보가 다시 보임).
  // 렌더 중 상태 조정 — React 권장 패턴 (prop이 바뀔 때 state 초기화)
  if (store.scope !== scope) {
    setStore({ scope, list: [] });
  }
  const candidates = store.scope === scope ? store.list : [];

  const addCandidate = useCallback(
    (c: EvidenceCandidate) => {
      if (!current) return false;
      const next = withCandidate(store.list, c);
      if (next === store.list) return false; // 같은 DocRef (합의 ②)
      setStore({ scope, list: next });
      return true;
    },
    [current, scope, store.list],
  );

  const removeCandidate = useCallback(
    (doc: DocRef) => setStore((s) => ({ ...s, list: withoutCandidate(s.list, doc) })),
    [],
  );

  const value = useMemo<BackRoomFrameValue>(
    () => ({ ...context, candidates, addCandidate, removeCandidate }),
    [context, candidates, addCandidate, removeCandidate],
  );

  return <BackRoomContext.Provider value={value}>{children}</BackRoomContext.Provider>;
}

/** 3칸 배치 (Action Item · 검색 · 증빙). 패널 테스트들이 이 배치로 씁니다 */
export function BackRoomFrame({ context, actionList, searchPanel, evidencePanel }: Props) {
  return (
    <BackRoomProvider context={context}>
      <div className="grid h-full grid-cols-[minmax(260px,1fr)_1.3fr_1.3fr] gap-4">
        <Slot title="Action Item" owner="유수환">{actionList}</Slot>
        <Slot title="검색 결과" owner="최윤지">{searchPanel}</Slot>
        <Slot title="증빙 · 검증" owner="신예림">{evidencePanel}</Slot>
      </div>
    </BackRoomProvider>
  );
}
