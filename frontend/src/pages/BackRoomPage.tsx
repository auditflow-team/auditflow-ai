// Back Room (담당: 유수환) — 2026-11-11 화면 구성
// ① 통합 목록: Action Item · Error를 탭으로 한 목록에서, Response 지연 순. 행을 누르면 목록이 왼쪽으로 접히고 오른쪽에 작업 창
// ② 작업 창: 상태에 따라 관련 문서 Top 5(최윤지 검색 패널) · 제출 문서 확인 / 공개 승인 / 보완(신예림 증빙 패널)
// ③ Back room / 복도 / Front room 대응 상황은 모든 화면 하단의 Room 현황 줄(RoomStatusBar)
// 2026-11-14 화면 피드백: QA Review 탭은 누구에게나 보임(결정 버튼은 QA 역할만 — 서버가 다시 확인). 어느 목록에서 골랐는지에 따라 작업 창 탭이 다름
// 검색·증빙 패널은 각 담당자 컴포넌트를 그대로 넣습니다 (파일 수정 없음). 판정은 모두 서버가 합니다.
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useIsMutating, useQueryClient } from "@tanstack/react-query";
import { MOCK_SESSION } from "@/mocks";
import { useCurrentActorOption } from "@/app/actor";
import { useNow } from "@/features/action-items/useNow";
import { usePeople } from "@/features/action-items/people";
import { ReassignDialog } from "@/features/action-items/ReassignDialog";
import { reassignMode } from "@/features/action-items/cardLogic";
import { useLiveActionItems } from "@/features/command-center/hooks";
import { useTickets } from "@/features/evidence/hooks";
import { latestByItem, useFrontRoomResults, type FrontRoomResultValue } from "@/features/front-room/results";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import { BackRoomList, type ListTab } from "@/features/back-room/BackRoomList";
import { WorkPane } from "@/features/back-room/WorkPane";
import { fixingIds, stageOf } from "@/features/action-items/stage";
import {
  EMPTY_ERROR_FILTERS,
  EMPTY_ITEM_FILTERS,
  buildErrorRows,
  filterErrorRows,
  filterItems,
  sortItems,
  type ErrorFilters,
  type ItemFilters,
} from "@/features/back-room/logic";

const SESSION = MOCK_SESSION.audit_session_id;

/** 증빙 패널(신예림)에서 제출·승인 등이 끝나면 Action Item 목록·Front Room 결과도 바로 다시 읽음 (그 패널은 증빙 조회만 갱신) */
function useRefreshAfterMutations() {
  const qc = useQueryClient();
  const busy = useIsMutating();
  const was = useRef(busy);
  useEffect(() => {
    if (was.current > 0 && busy === 0) {
      void qc.invalidateQueries({ queryKey: ["action-items"] });
      void qc.invalidateQueries({ queryKey: ["front-room-results"] });
    }
    was.current = busy;
  }, [busy, qc]);
}

export function BackRoomPage() {
  useRefreshAfterMutations();
  const { data: items = [], isSuccess: itemsLoaded } = useLiveActionItems(SESSION);
  const { data: people = [] } = usePeople();
  const { data: ticketPage } = useTickets(SESSION, true);
  const { data: results = [] } = useFrontRoomResults(SESSION);
  // [MOCK] 사이드바 시연용 역할 전환에서 고른 사람·역할 (실제 로그인 아님)
  const { actor } = useCurrentActorOption();
  const now = useNow(15_000);

  const [tab, setTab] = useState<ListTab>("items");
  const [itemFilters, setItemFilters] = useState<ItemFilters>(EMPTY_ITEM_FILTERS);
  const [errorFilters, setErrorFilters] = useState<ErrorFilters>(EMPTY_ERROR_FILTERS);

  // Command Center에서 행을 누르면 /back-room?item=<id>로 와서 그 건이 선택됨
  const [params, setParams] = useSearchParams();
  const linked = params.get("item");
  const [selection, setSelection] = useState<{ itemId: string; ticketId: string | null; from: ListTab } | null>(
    linked ? { itemId: linked, ticketId: null, from: "items" } : null,
  );
  useEffect(() => {
    if (linked) setSelection({ itemId: linked, ticketId: null, from: "items" });
  }, [linked]);
  const [reassignOpen, setReassignOpen] = useState(false);

  const lastResult = useMemo(() => {
    const m = new Map<string, FrontRoomResultValue>();
    for (const [id, r] of latestByItem(results)) m.set(id, r.result);
    return m;
  }, [results]);

  const fixing = useMemo(() => fixingIds(ticketPage?.items ?? []), [ticketPage]);
  const visibleItems = useMemo(
    () => sortItems(filterItems(items, itemFilters, lastResult, fixing), itemFilters.sort, actor, now),
    [items, itemFilters, lastResult, fixing, actor, now],
  );
  // QA Review 탭 (2026-11-13 ADR-018, 2026-11-14 누구에게나 표시): QA 승인 전 감사 대기 건. Action Item 탭에서도 빠지지 않음
  const qaItems = useMemo(() => items.filter((i) => stageOf(i) === "QA 검토"), [items]);
  const allErrors = useMemo(() => buildErrorRows(ticketPage?.items ?? [], items), [ticketPage, items]);
  const visibleErrors = useMemo(() => filterErrorRows(allErrors, errorFilters), [allErrors, errorFilters]);

  // 선택은 **이 감사 세션 목록에 있는 건일 때만** 씁니다. 다른 세션 건·없는 건·잘못된 값은 패널에 넘기지 않음 (#134)
  const selected = selection ? items.find((i) => i.id === selection.itemId) : undefined;
  const selectedError = selection?.ticketId ? allErrors.find((r) => r.ticket.id === selection.ticketId) ?? null : null;
  const badLink = itemsLoaded && linked !== null && !items.some((i) => i.id === linked);
  const clearLink = () => linked && setParams({}, { replace: true });

  const reassignItemMode = selected ? reassignMode(selected, actor) : null;

  return (
    <BackRoomProvider
      context={{
        audit_session_id: SESSION,
        department_code: selected?.department_codes[0] ?? null,
        action_item_id: selected?.id ?? null,
        actor,
      }}
    >
      <div className="flex h-full min-h-0 flex-col gap-3">
        {badLink && (
          <div role="alert" className="rounded-md bg-amber-soft px-3 py-2 text-xs text-amber">
            링크의 Action Item을 이 감사 세션에서 찾을 수 없습니다. 목록에서 다시 골라 주세요.
            <button className="ml-2 underline" onClick={() => setParams({}, { replace: true })}>
              링크 지우기
            </button>
          </div>
        )}
        <div className={selected ? "grid min-h-0 flex-1 grid-cols-[minmax(320px,0.8fr)_2fr] gap-4" : "min-h-0 flex-1"}>
          <BackRoomList
            tab={tab}
            onTab={setTab}
            compact={!!selected}
            items={visibleItems}
            allItems={items}
            qaItems={qaItems}
            errors={visibleErrors}
            allErrors={allErrors}
            itemFilters={itemFilters}
            onItemFilters={setItemFilters}
            errorFilters={errorFilters}
            onErrorFilters={setErrorFilters}
            people={people}
            me={actor}
            now={now}
            lastResult={lastResult}
            fixing={fixing}
            selectedItemId={selected?.id ?? null}
            selectedTicketId={selectedError?.ticket.id ?? null}
            onSelectItem={(id) => {
              setSelection({ itemId: id, ticketId: null, from: tab === "qa" ? "qa" : "items" });
              clearLink(); // 링크로 온 뒤 다른 건을 고르면 URL도 비움
            }}
            onSelectError={(row) => {
              setSelection({ itemId: row.ticket.action_item_id, ticketId: row.ticket.id, from: "errors" });
              clearLink();
            }}
          />
          {selected && (
            <WorkPane
              key={`${selected.id}|${selectedError?.ticket.id ?? ""}|${selection?.from}`}
              item={selected}
              fixing={fixing.has(selected.id)}
              fixTicketId={allErrors.find((r) => r.ticket.action_item_id === selected.id)?.ticket.id ?? null}
              error={selectedError}
              source={selection?.from ?? "items"}
              people={people}
              me={actor}
              onClose={() => {
                setSelection(null);
                clearLink();
              }}
              onReassign={() => setReassignOpen(true)}
              onGoToError={(ticketId) => {
                setTab("errors");
                setSelection({ itemId: selected.id, ticketId, from: "errors" });
              }}
            />
          )}
        </div>
      </div>
      {reassignOpen && selected && reassignItemMode && (
        <ReassignDialog item={selected} people={people} mode={reassignItemMode} onClose={() => setReassignOpen(false)} />
      )}
    </BackRoomProvider>
  );
}
