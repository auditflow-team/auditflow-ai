// Command Center — 전체 Action Item 관제 (담당: 유수환, 2026-11-09 개편)
// ① 대시보드(Action Item 상태별 건수·1시간 이상 경과 / Fail item 건수·사유별 건수, 2026-11-11) ② 필터(감사관 → 담당자 → status → 응답 지연) + 표 ③ 최근 활동 ④ 사무실 현황 애니메이션.
// 모두 읽기 전용, 15초마다 갱신. 이 화면에는 사무실 현황(④)이 있어 공통 하단 줄(RoomStatusBar)은 숨깁니다 (AppLayout).
import { useMemo, useState } from "react";
import { useNow } from "@/features/action-items/useNow";
import { useNavigate } from "react-router-dom";
import { Clock, OctagonX, UserRoundX } from "lucide-react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Badge } from "@/shared/ui/badge";
import { cn } from "@/shared/lib/utils";
import { ACTION_ITEM_STATUSES, type ActionItemStatus, type Person } from "@/shared/contracts";
import { ActionStatusBadge, STATUS_LABEL } from "@/features/action-items/ActionStatusBadge";
import { elapsedMinutes, formatElapsed } from "@/features/action-items/cardLogic";
import { personName, usePeople } from "@/features/action-items/people";
import { departmentLabel } from "@/mocks/masterData.mock";
import { describe } from "@/features/command-center/activity";
import type { AuditEvent } from "@/features/notifications/rules";
import { useActivity, useLiveActionItems, useOpenTickets } from "@/features/command-center/hooks";
import { RESULT_LABEL, RESULT_TONE, latestByItem, useFrontRoomResults, type FrontRoomResult } from "@/features/front-room/results";
import {
  EMPTY_FILTERS,
  attentionTotals,
  auditorCodeOf,
  buildRows,
  filterRows,
  pipelineCounts,
  sortRows,
  type Attention,
  type Filters,
  type Row,
} from "@/features/command-center/logic";
import { MOCK_SESSION } from "@/mocks";
import { OfficeFloorCard } from "@/features/office-floor/OfficeFloorCard";
import { STATUS_HELP, failSummary, type FailSummary } from "@/features/command-center/dashboard";

const ATTENTION_META: { key: keyof Attention; label: string; icon: typeof Clock; tone: string }[] = [
  { key: "delayed", label: "1시간 넘게 경과 (응답 지연)", icon: Clock, tone: "text-amber" },
  { key: "blocked", label: "막힌 Error", icon: OctagonX, tone: "text-bad" },
  { key: "reassign", label: "재배정 필요", icon: UserRoundX, tone: "text-bad" },
];

export function CommandCenterPage() {
  const session = MOCK_SESSION.audit_session_id;
  const { data: items = [] } = useLiveActionItems(session);
  const { data: tickets = [] } = useOpenTickets(session);
  const { data: people = [] } = usePeople();
  const { data: events = [] } = useActivity(session);
  const { data: results = [] } = useFrontRoomResults(session);
  const latest = useMemo(() => latestByItem(results), [results]);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const navigate = useNavigate();
  const now = useNow();

  const rows = useMemo(() => buildRows(items, tickets, now), [items, tickets, now]);
  const visible = useMemo(() => sortRows(filterRows(rows, filters)), [rows, filters]);
  const totals = attentionTotals(rows);
  const fail = useMemo(() => failSummary(tickets, new Map([...latest].map(([id, r]) => [id, r.result]))), [tickets, latest]);
  const open = (id: string) => navigate(`/back-room?item=${encodeURIComponent(id)}`);

  return (
    <div className="space-y-4">
      <Dashboard
        counts={pipelineCounts(items)}
        total={items.length}
        totals={totals}
        fail={fail}
        filters={filters}
        onStatus={(status) => setFilters((f) => ({ ...f, status: f.status === status ? null : status }))}
        onAttention={(key) => setFilters((f) => ({ ...f, attention: f.attention === key ? null : key }))}
        onOpenBackRoom={() => navigate("/back-room")}
      />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <Card className="min-w-0">
          <CardHeader title={`Action Item ${visible.length}건 / 전체 ${rows.length}건`} extra={<span className="text-xs text-muted">15초마다 갱신 · 행을 누르면 Back Room</span>} />
          <FilterBar rows={rows} people={people} filters={filters} onChange={setFilters} />
          <ItemTable rows={visible} people={people} now={now} results={latest} onOpen={open} />
        </Card>
        <Card className="min-w-0">
          <CardHeader title="최근 활동" extra={<span className="text-xs text-muted">최근 20건</span>} />
          <ActivityFeed events={events} rows={rows} people={people} onOpen={open} />
        </Card>
      </div>
      <OfficeFloorCard sessionId={session} items={items} people={people} />
    </div>
  );
}

/** ① 대시보드 (2026-11-11 유수환 결정): 왼쪽 Action Item(전체 접수 · 1시간 이상 경과 · 상태별 건수와 설명), 오른쪽 Fail item(건수 · 사유별 건수) */
function Dashboard(props: {
  counts: { status: ActionItemStatus; count: number }[];
  total: number;
  totals: Record<keyof Attention, number>;
  fail: FailSummary;
  filters: Filters;
  onStatus: (s: ActionItemStatus) => void;
  onAttention: (k: keyof Attention) => void;
  onOpenBackRoom: () => void;
}) {
  const { counts, total, totals, fail, filters, onStatus, onAttention, onOpenBackRoom } = props;
  const maxReason = Math.max(1, ...fail.reasons.map((r) => r.count));
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(300px,1fr)]">
      <Card className="space-y-3 p-4">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-base font-bold">Action Item</h2>
          <span className="text-xs text-muted">숫자를 누르면 아래 표가 그 조건으로 걸러집니다</span>
        </div>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <Kpi label="전체 접수" value={total} tone="text-navy" />
          {ATTENTION_META.map(({ key, label, icon: Icon, tone }) => (
            <Kpi
              key={key}
              label={label}
              value={totals[key]}
              tone={totals[key] ? tone : "text-muted"}
              icon={<Icon className={cn("size-4", totals[key] ? tone : "text-muted")} aria-hidden />}
              pressed={filters.attention === key}
              onClick={() => onAttention(key)}
            />
          ))}
        </div>
        <ol className="grid grid-cols-2 gap-2 md:grid-cols-4" aria-label="상태별 건수">
          {counts.map(({ status, count }) => (
            <li key={status}>
              <button
                type="button"
                onClick={() => onStatus(status)}
                aria-pressed={filters.status === status}
                className={cn(
                  "flex h-full w-full flex-col rounded-lg border px-3 py-2 text-left",
                  filters.status === status ? "border-navy bg-navy-soft" : "border-line hover:bg-canvas",
                  count === 0 && "opacity-60",
                )}
              >
                <span className="text-xs font-medium">
                  {STATUS_LABEL[status]} <span className="text-[10px] text-muted">{status}</span>
                </span>
                <span className="text-2xl font-semibold tabular-nums">
                  {count}
                  <span className="ml-0.5 text-xs font-normal text-muted">건</span>
                </span>
                <span className="mt-1 h-1 w-full overflow-hidden rounded bg-canvas" aria-hidden>
                  <span className="block h-full rounded bg-navy" style={{ width: `${total ? (count / total) * 100 : 0}%` }} />
                </span>
                <span className="mt-1 text-[11px] leading-snug text-muted">{STATUS_HELP[status]}</span>
              </button>
            </li>
          ))}
        </ol>
      </Card>
      <Card className="flex flex-col gap-3 p-4">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-base font-bold">Fail item</h2>
          <button type="button" className="text-xs text-muted underline" onClick={onOpenBackRoom}>
            Back Room Error 탭에서 보완 →
          </button>
        </div>
        <div className="rounded-lg border border-line px-3 py-2">
          <div className="text-xs font-medium">Fail item 현황</div>
          <div className={cn("text-3xl font-semibold tabular-nums", fail.items ? "text-bad" : "text-muted")}>
            {fail.items}
            <span className="ml-0.5 text-sm font-normal text-muted">건</span>
          </div>
          <div className="text-[11px] text-muted">
            열린 Error {fail.openTickets}개 · Front Room Fail {fail.frontRoomFail}건 (한 건은 한 번만 셈)
          </div>
        </div>
        <div className="min-h-0 flex-1 rounded-lg border border-line px-3 py-2">
          <div className="mb-1.5 text-xs font-medium">사유별 건수</div>
          {fail.reasons.length === 0 ? (
            <p className="py-3 text-center text-xs text-muted">열린 Error·Fail이 없습니다.</p>
          ) : (
            <ul className="space-y-1.5">
              {fail.reasons.map(({ reason, count }) => (
                <li key={reason} className="grid grid-cols-[88px_1fr_28px] items-center gap-2 text-xs">
                  <span className="truncate" title={reason}>{reason}</span>
                  <span className="h-2 overflow-hidden rounded bg-canvas" aria-hidden>
                    <span className="block h-full rounded bg-bad" style={{ width: `${(count / maxReason) * 100}%` }} />
                  </span>
                  <span className="text-right font-semibold tabular-nums">{count}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Card>
    </div>
  );
}

function Kpi(props: { label: string; value: number; tone: string; icon?: React.ReactNode; pressed?: boolean; onClick?: () => void }) {
  const { label, value, tone, icon, pressed, onClick } = props;
  const body = (
    <>
      <span className="flex items-center gap-1.5 text-xs text-muted">
        {icon}
        {label}
      </span>
      <span className={cn("text-3xl font-semibold tabular-nums", tone)}>
        {value}
        <span className="ml-0.5 text-sm font-normal text-muted">건</span>
      </span>
    </>
  );
  const cls = "flex flex-col rounded-lg border px-3 py-2 text-left";
  return onClick ? (
    <button type="button" onClick={onClick} aria-pressed={pressed} className={cn(cls, pressed ? "border-navy bg-navy-soft" : "border-line hover:bg-canvas")}>
      {body}
    </button>
  ) : (
    <div className={cn(cls, "border-line bg-navy-soft/40")}>{body}</div>
  );
}

const selectCls = "rounded-lg border border-line bg-surface px-2 py-1.5 text-sm";

function FilterBar({ rows, people, filters, onChange }: { rows: Row[]; people: readonly Person[]; filters: Filters; onChange: (f: Filters) => void }) {
  const auditors = [...new Set(rows.map((r) => auditorCodeOf(r.item)).filter((c): c is string => !!c))].sort();
  const assignees = [...new Set(rows.map((r) => r.item.assignee_id).filter((id): id is string => !!id))].sort((a, b) =>
    (personName(people, a) ?? a).localeCompare(personName(people, b) ?? b, "ko"),
  );
  const active = filters.auditor || filters.assignee || filters.status || filters.delayedOnly || filters.attention;
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
      <label className="sr-only" htmlFor="cc-auditor">감사관</label>
      <select id="cc-auditor" className={selectCls} value={filters.auditor ?? ""} onChange={(e) => onChange({ ...filters, auditor: e.target.value || null })}>
        <option value="">감사관 전체</option>
        {auditors.map((c) => <option key={c} value={c}>감사관 {c}</option>)}
      </select>
      <label className="sr-only" htmlFor="cc-assignee">담당자</label>
      <select id="cc-assignee" className={selectCls} value={filters.assignee ?? ""} onChange={(e) => onChange({ ...filters, assignee: e.target.value || null })}>
        <option value="">담당자 전체</option>
        {assignees.map((id) => <option key={id} value={id}>{personName(people, id)}</option>)}
      </select>
      <label className="sr-only" htmlFor="cc-status">status</label>
      <select
        id="cc-status"
        className={selectCls}
        value={filters.status ?? ""}
        onChange={(e) => onChange({ ...filters, status: (e.target.value || null) as ActionItemStatus | null })}
      >
        <option value="">status 전체</option>
        {ACTION_ITEM_STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
      </select>
      <label className="inline-flex items-center gap-1.5 text-sm">
        <input id="cc-delayed" type="checkbox" checked={filters.delayedOnly} onChange={(e) => onChange({ ...filters, delayedOnly: e.target.checked })} />
        응답 지연만 (1시간 초과)
      </label>
      {active && (
        <button type="button" className="ml-auto text-xs text-muted underline" onClick={() => onChange(EMPTY_FILTERS)}>
          필터 지우기
        </button>
      )}
    </div>
  );
}

function ItemTable({ rows, people, now, results, onOpen }: { rows: Row[]; people: readonly Person[]; now: number; results: ReadonlyMap<string, FrontRoomResult>; onOpen: (id: string) => void }) {
  if (!rows.length) return <p className="p-6 text-center text-sm text-muted">조건에 맞는 Action Item이 없습니다.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[760px] text-sm">
        <thead>
          <tr className="border-b border-line text-left text-xs text-muted">
            <th className="px-4 py-2 font-medium">번호</th>
            <th className="px-2 py-2 font-medium">제목</th>
            <th className="px-2 py-2 font-medium">부서</th>
            <th className="px-2 py-2 font-medium">담당 / 책임</th>
            <th className="px-2 py-2 font-medium">상태</th>
            <th className="px-2 py-2 font-medium">경과</th>
            <th className="px-2 py-2 font-medium">Error</th>
            <th className="px-4 py-2 font-medium">주의</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ item, tickets, attention }) => {
            const minutes = elapsedMinutes(item.status_changed_at, now);
            return (
              <tr
                key={item.id}
                onClick={() => onOpen(item.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onOpen(item.id);
                  }
                }}
                tabIndex={0}
                className="cursor-pointer border-b border-line last:border-0 hover:bg-canvas focus-visible:bg-canvas"
              >
                <td className="px-4 py-2 font-mono text-xs font-semibold text-front">{item.display_no ?? "—"}</td>
                <td className="max-w-[220px] truncate px-2 py-2 font-medium">{item.title || "(제목 없음)"}</td>
                <td className="px-2 py-2 text-xs">{item.department_codes[0] ? departmentLabel(item.department_codes[0]) : <span className="text-muted">배정 전</span>}</td>
                <td className="px-2 py-2 text-xs">
                  {item.assignee_id ? (
                    <>
                      {personName(people, item.assignee_id)} <span className="text-muted">/ {personName(people, item.reviewer_id) ?? "—"}</span>
                    </>
                  ) : (
                    <span className="text-muted">—</span>
                  )}
                </td>
                <td className="px-2 py-2">
                  <div className="flex flex-wrap items-center gap-1">
                    <ActionStatusBadge status={item.status} />
                    {results.get(item.id) && <Badge tone={RESULT_TONE[results.get(item.id)!.result]}>FR {RESULT_LABEL[results.get(item.id)!.result]}</Badge>}
                  </div>
                </td>
                <td className={cn("px-2 py-2 text-xs tabular-nums", attention.delayed ? "font-semibold text-amber" : "text-muted")}>
                  {minutes === null ? "—" : formatElapsed(minutes)}
                </td>
                <td className="px-2 py-2 text-xs tabular-nums">
                  {tickets.blocking > 0 && <span className="font-semibold text-bad">막힘 {tickets.blocking}</span>}
                  {tickets.blocking > 0 && tickets.warning > 0 && " · "}
                  {tickets.warning > 0 && <span className="text-muted">경고 {tickets.warning}</span>}
                  {!tickets.blocking && !tickets.warning && <span className="text-muted">0</span>}
                </td>
                <td className="px-4 py-2">
                  <div className="flex flex-wrap gap-1">
                    {attention.reassign && <Badge tone="bad">재배정</Badge>}
                    {attention.blocked && <Badge tone="bad">막힘</Badge>}
                    {attention.delayed && <Badge tone="amber">지연</Badge>}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ActivityFeed({
  events,
  rows,
  people,
  onOpen,
}: {
  events: readonly AuditEvent[];
  rows: Row[];
  people: readonly Person[];
  onOpen: (id: string) => void;
}) {
  const labels = useMemo(() => new Map(rows.map((r) => [r.item.id, r.item.display_no ?? r.item.title])), [rows]);
  const names = useMemo(() => new Map(people.map((p) => [p.person_id, p.name])), [people]);
  if (!events.length) return <p className="p-6 text-center text-sm text-muted">아직 기록된 활동이 없습니다.</p>;
  return (
    <ol className="divide-y divide-line">
      {events.map((e) => {
        const line = describe(e, labels, names);
        const clickable = !!line.actionItemId && labels.has(line.actionItemId);
        return (
          <li key={line.id}>
            <button
              type="button"
              disabled={!clickable}
              onClick={() => clickable && onOpen(line.actionItemId!)}
              className="flex w-full gap-3 px-4 py-2 text-left text-sm enabled:hover:bg-canvas"
            >
              <span className="shrink-0 font-mono text-xs text-muted tabular-nums">{line.time}</span>
              <span className="min-w-0">
                <span className="block">{line.text}</span>
                <span className="block text-xs text-muted">{line.who}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

