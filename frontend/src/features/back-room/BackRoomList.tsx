// Back Room 통합 목록 (담당: 유수환, 2026-11-11). Action Item · Error를 탭으로 한 목록에서, 지연된 것부터.
// 2026-11-13: 탭 Action Item · Error Item · QA Review(QA 승인 전 감사 대기 건 — 2026-11-14부터 누구에게나 표시, 결정은 QA만). Status는 화면 단계 이름(stage.ts)
// 행을 누르면 목록이 왼쪽으로 접히고(Action item · Status만) 오른쪽에 작업 창이 열립니다.
import type { ActionItem, ActorContext, Person } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { Badge } from "@/shared/ui/badge";
import { STAGES, STAGE_TONE, stageOf } from "@/features/action-items/stage";
import { personName } from "@/features/action-items/people";
import type { FrontRoomResultValue } from "@/features/front-room/results";
import {
  ERROR_KIND_LABEL,
  ERROR_REASON_LABEL,
  auditorCodes,
  responseOf,
  type ErrorFilters,
  type ErrorKind,
  type ErrorRow,
  type ItemFilters,
} from "./logic";

export type ListTab = "items" | "errors" | "qa";

const KIND_ICON: Record<ErrorKind, string> = { RULE: "🤖", REVIEWER: "👤", QA: "👤", ASSIGNEE: "👤" };
const selectCls = "h-8 rounded-full border border-line bg-surface px-3 text-xs text-ink";

interface Props {
  tab: ListTab;
  onTab: (t: ListTab) => void;
  /** 오른쪽 작업 창이 열려 있으면 접힌 목록 (Action item · Status만, 필터는 Response 열 제외) */
  compact: boolean;
  items: readonly ActionItem[];
  allItems: readonly ActionItem[];
  /** QA Review 탭: QA 승인 전 감사 대기 건 (넘기지 않으면 탭을 숨김) */
  qaItems?: readonly ActionItem[];
  errors: readonly ErrorRow[];
  allErrors: readonly ErrorRow[];
  itemFilters: ItemFilters;
  onItemFilters: (f: ItemFilters) => void;
  errorFilters: ErrorFilters;
  onErrorFilters: (f: ErrorFilters) => void;
  people: readonly Person[];
  me: ActorContext;
  now: number;
  lastResult: ReadonlyMap<string, FrontRoomResultValue>;
  /** 열린 BLOCKING 오류가 있는 건 (단계 '보완 중') */
  fixing: ReadonlySet<string>;
  selectedItemId: string | null;
  selectedTicketId: string | null;
  onSelectItem: (id: string) => void;
  onSelectError: (row: ErrorRow) => void;
}

export function BackRoomList(p: Props) {
  return (
    <section aria-label="Back Room 목록" className="flex h-full min-h-0 flex-col rounded-xl border border-line bg-surface">
      <div className="flex items-center justify-between gap-2 px-4 pt-3">
        <div role="tablist" aria-label="목록 종류" className="inline-flex rounded-full bg-canvas p-1">
          <TabButton active={p.tab === "items"} onClick={() => p.onTab("items")} label="Action Item" count={p.allItems.length} />
          <TabButton active={p.tab === "errors"} onClick={() => p.onTab("errors")} label="Error Item" count={p.allErrors.length} />
          {p.qaItems && <TabButton active={p.tab === "qa"} onClick={() => p.onTab("qa")} label="QA Review" count={p.qaItems.length} />}
        </div>
        {!p.compact && p.tab === "items" && <span className="text-xs text-muted">Error 탭: 🤖 규칙 검증 · 👤 책임자 반려·문제 보고</span>}
      </div>
      {p.tab === "errors" ? <ErrorTable {...p} /> : p.tab === "qa" && p.qaItems ? <ItemTable {...p} items={p.qaItems} qaTab /> : <ItemTable {...p} />}
    </section>
  );
}

function TabButton({ active, onClick, label, count }: { active: boolean; onClick: () => void; label: string; count: number }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn("rounded-full px-4 py-1.5 text-sm font-medium", active ? "bg-surface text-ink shadow-sm" : "text-muted")}
    >
      {label} <span className="ml-1 text-bad">{count}</span>
    </button>
  );
}

// ---------------------------------------------------------------- Action Item 탭

function ItemTable(p: Props & { qaTab?: boolean }) {
  const f = p.itemFilters;
  const assignees = [...new Set(p.allItems.map((i) => i.assignee_id).filter((id): id is string => !!id))];
  const set = (patch: Partial<ItemFilters>) => p.onItemFilters({ ...f, ...patch });
  return (
    <>
      {p.qaTab ? (
        <p className="px-4 py-3 text-xs text-muted">책임자 승인을 받은 건입니다. 제출 문서를 열어 보고 QA 승인(→ 일정 수립) 또는 Fail(→ 담당자 보완)을 정하세요.</p>
      ) : (
      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        <select aria-label="감사관" className={selectCls} value={f.auditor ?? ""} onChange={(e) => set({ auditor: e.target.value || null })}>
          <option value="">감사관: 전체</option>
          {auditorCodes(p.allItems).map((c) => <option key={c} value={c}>감사관 {c}</option>)}
        </select>
        <select aria-label="담당자" className={selectCls} value={f.assignee ?? ""} onChange={(e) => set({ assignee: e.target.value || null })}>
          <option value="">담당자: 전체</option>
          {assignees.map((id) => <option key={id} value={id}>{personName(p.people, id) ?? id}</option>)}
        </select>
        <select aria-label="Status" className={selectCls} value={f.status ?? ""} onChange={(e) => set({ status: (e.target.value || null) as ItemFilters["status"] })}>
          <option value="">Status: 전체</option>
          {STAGES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        {!p.compact && (
          <select
            aria-label="정렬"
            className={cn(selectCls, "border-bad/50 text-bad")}
            value={f.sort}
            onChange={(e) => set({ sort: e.target.value as ItemFilters["sort"] })}
          >
            <option value="RESPONSE">정렬: Response 지연 순</option>
            <option value="MINE">정렬: 내 담당 먼저</option>
          </select>
        )}
      </div>
      )}
      <div className="min-h-0 flex-1 overflow-auto px-2">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-muted">
            <tr className="border-b border-line">
              <th className="px-3 py-2 font-medium">Action item</th>
              {!p.compact && <th className="px-3 py-2 font-medium">담당자</th>}
              {!p.compact && <th className="px-3 py-2 font-medium">책임자</th>}
              <th className="px-3 py-2 font-medium">Status</th>
              {!p.compact && <th className="px-3 py-2 font-medium">Response</th>}
            </tr>
          </thead>
          <tbody>
            {p.items.map((i) => {
              const selected = i.id === p.selectedItemId;
              const r = responseOf(i, p.now);
              const stage = stageOf(i, p.lastResult.get(i.id), p.fixing.has(i.id));
              return (
                <tr
                  key={i.id}
                  onClick={() => p.onSelectItem(i.id)}
                  aria-selected={selected}
                  className={cn("cursor-pointer border-b border-line/60 hover:bg-canvas", selected && "outline outline-2 -outline-offset-2 outline-amber")}
                >
                  <td className="px-3 py-2.5">
                    <span className="mr-2 font-semibold tabular-nums">{i.display_no ?? "—"}</span>
                    <span className="font-medium">{i.title || "(제목 없음)"}</span>
                  </td>
                  {!p.compact && (
                    <td className="px-3 py-2.5">{personName(p.people, i.assignee_id) ?? "—"}</td>
                  )}
                  {!p.compact && (
                    <td className="px-3 py-2.5 text-muted">
                      {personName(p.people, i.reviewer_id) ?? "—"}
                      {i.needs_reassignment && <Badge tone="bad" className="ml-1">재배정 필요</Badge>}
                    </td>
                  )}
                  <td className="px-3 py-2.5">
                    <Badge tone={STAGE_TONE[stage]}>{stage}</Badge>
                  </td>
                  {!p.compact && (
                    <td className={cn("px-3 py-2.5 tabular-nums", r.overdue ? "font-semibold text-bad" : "text-ink")}>
                      {r.overdue && <span aria-hidden className="mr-1.5 inline-block size-2.5 rounded-full bg-bad align-middle" />}
                      {r.text}
                      {r.overdue && <span className="sr-only"> (1시간 넘음)</span>}
                    </td>
                  )}
                </tr>
              );
            })}
            {!p.items.length && (
              <tr>
                <td colSpan={5} className="px-3 py-6 text-center text-xs text-muted">조건에 맞는 Action Item이 없습니다.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {!p.compact && (
        <p className="border-t border-line px-4 py-2 text-[11px] text-muted">
          배정 완료 → (보완 중) → 검토 중 → QA 검토 → 일정 수립 중 → 감사 대기 중 → Pass/Fail · 재배정 필요 = 담당자·책임자 비활성 ·
          Response = 지금 상태가 된 뒤 흐른 시간 (1시간 넘으면 빨간불, 표시만)
        </p>
      )}
    </>
  );
}

// ---------------------------------------------------------------- Error 탭

function ErrorTable(p: Props) {
  const f = p.errorFilters;
  const set = (patch: Partial<ErrorFilters>) => p.onErrorFilters({ ...f, ...patch });
  const makers = [...new Set(p.allErrors.map((r) => r.ticket.created_by).filter((id): id is string => !!id))];
  const reasons = [...new Set(p.allErrors.map((r) => r.reason))];
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        <select aria-label="종류" className={selectCls} value={f.kind ?? ""} onChange={(e) => set({ kind: (e.target.value || null) as ErrorKind | null })}>
          <option value="">종류: 전체</option>
          {(Object.keys(ERROR_KIND_LABEL) as ErrorKind[]).map((k) => <option key={k} value={k}>{KIND_ICON[k]} {ERROR_KIND_LABEL[k]}</option>)}
        </select>
        <select aria-label="반려자" className={selectCls} value={f.by ?? ""} onChange={(e) => set({ by: e.target.value || null })}>
          <option value="">반려자: 전체</option>
          {makers.map((id) => <option key={id} value={id}>{personName(p.people, id) ?? id}</option>)}
        </select>
        <select aria-label="사유" className={selectCls} value={f.reason ?? ""} onChange={(e) => set({ reason: e.target.value || null })}>
          <option value="">사유: 전체</option>
          {reasons.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
      </div>
      <div className="min-h-0 flex-1 overflow-auto px-2">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-muted">
            <tr className="border-b border-line">
              <th className="px-3 py-2 font-medium">Action item</th>
              {!p.compact && <th className="px-3 py-2 font-medium">종류 · 만든 사람</th>}
              <th className="px-3 py-2 font-medium">사유</th>
            </tr>
          </thead>
          <tbody>
            {p.errors.map((r) => {
              const selected = r.ticket.id === p.selectedTicketId;
              const maker = r.kind === "RULE" ? null : personName(p.people, r.ticket.created_by) ?? r.ticket.created_by;
              return (
                <tr
                  key={r.ticket.id}
                  onClick={() => r.item && p.onSelectError(r)}
                  aria-selected={selected}
                  aria-disabled={!r.item}
                  className={cn(
                    "border-b border-line/60",
                    r.item ? "cursor-pointer hover:bg-canvas" : "opacity-60",
                    selected && "outline outline-2 -outline-offset-2 outline-amber",
                  )}
                >
                  <td className="px-3 py-2.5">
                    <span aria-hidden className="mr-1.5">{KIND_ICON[r.kind]}</span>
                    <span className="mr-2 font-semibold tabular-nums">{r.item?.display_no ?? "—"}</span>
                    <span className="font-medium">{r.item?.title ?? "이 세션 목록에 없는 건"}</span>
                  </td>
                  {!p.compact && (
                    <td className="px-3 py-2.5 text-xs text-muted">
                      {ERROR_KIND_LABEL[r.kind]}
                      {maker && ` · ${maker}`}
                    </td>
                  )}
                  <td className="px-3 py-2.5">
                    <span title={r.detail} className={cn("font-semibold", r.ticket.severity === "BLOCKING" ? "text-bad" : "text-amber")}>
                      {r.reason}
                      {r.reason === ERROR_REASON_LABEL.OTHER && <span aria-hidden className="ml-1 text-xs">ⓘ</span>}
                    </span>
                  </td>
                </tr>
              );
            })}
            {!p.errors.length && (
              <tr>
                <td colSpan={3} className="px-3 py-6 text-center text-xs text-muted">열린 Error가 없습니다.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="border-t border-line px-4 py-2 text-[11px] text-muted">
        🤖 행은 티켓이 해결되면, 👤 행은 다시 제출하거나(문제 보고) 책임자가 승인하면(반려) 목록에서 빠집니다. ETC 사유는 커서를 올리면 보입니다.
      </p>
    </>
  );
}
