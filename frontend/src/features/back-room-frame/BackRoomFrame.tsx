// Back Room 공통 틀 (담당: 유수환). 패널 내용은 각 담당자가 만듭니다.
//  - searchPanel  : 최윤지 (검색 결과·PDF 열람)
//  - evidencePanel: 신예림 (증빙 선택·제출, Rule Engine 결과, Error List & QA Review)
import type { ReactNode } from "react";
import { Card, CardHeader } from "@/shared/ui/card";
import type { BackRoomPanelContext } from "@/shared/contracts";
import { BackRoomContext } from "./BackRoomContext";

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
  return (
    <BackRoomContext.Provider value={context}>
      <div className="grid h-full grid-cols-[minmax(260px,1fr)_1.3fr_1.3fr] gap-4">
        <Slot title="Action Item" owner="유수환">{actionList}</Slot>
        <Slot title="검색 결과" owner="최윤지">{searchPanel}</Slot>
        <Slot title="증빙 · 검증" owner="신예림">{evidencePanel}</Slot>
      </div>
    </BackRoomContext.Provider>
  );
}
