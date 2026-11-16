// Command Center — 전체 Action Item 관제 대시보드 (담당: 유수환, 2026-11-11 개편)
// 넓은 화면에서는 한 화면에 (낮은 화면은 겹치지 않고 스크롤, 2026-11-13): ① Action Item(전체 접수 · 1시간 넘게 경과 · 막힌 Error · 재배정 필요 + 단계별 진행 7단계)
// ② Error item(열린 Error가 있는 건 수 + 사유 7가지별 건수) ③ Front Room 결과(감사 완료·Pass·Fail 분류) ④ 사무실 현황 애니메이션.
// 2026-11-16 배치: Action Item 카드 왼쪽 = 네모 칸(위 4칸 · 아래 Front Room 결과, FAIL은 2×2), 오른쪽 = 단계별 진행 목록(①→⑦ 화살표, 설명은 툴팁).
// 숫자 옆 단위 '건'은 쓰지 않음 (모든 칸 통일).
// 모두 읽기 전용, 15초마다 갱신. 건별 처리는 Back Room에서 합니다 (표·최근 활동은 2026-11-11에 뺌).
// 이 화면에는 사무실 현황이 있어 공통 하단 줄(RoomStatusBar)은 숨깁니다 (AppLayout).
import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { Clock, OctagonX, UserRoundX } from "lucide-react";
import { Card } from "@/shared/ui/card";
import { cn } from "@/shared/lib/utils";
import { STAGE_HELP, fixingIds } from "@/features/action-items/stage";
import { useNow } from "@/features/action-items/useNow";
import { usePeople } from "@/features/action-items/people";
import { useLiveActionItems, useOpenTickets } from "@/features/command-center/hooks";
import { attentionTotals, buildRows, stageCounts, type Attention } from "@/features/command-center/logic";
import { errorSummary, resultSummary } from "@/features/command-center/dashboard";
import { latestByItem, outcomeOf, useFrontRoomResults } from "@/features/front-room/results";
import { Figure } from "@/features/office-floor/OfficeFloor";
import { OfficeFloorCard } from "@/features/office-floor/OfficeFloorCard";
import { MOCK_SESSION } from "@/mocks";

const ATTENTION_META: { key: keyof Attention; label: string; icon: typeof Clock; tone: string }[] = [
  { key: "delayed", label: "1시간 넘게 경과", icon: Clock, tone: "text-amber" },
  { key: "blocked", label: "막힌 Error", icon: OctagonX, tone: "text-bad" },
  { key: "reassign", label: "재배정 필요", icon: UserRoundX, tone: "text-bad" },
];

export function CommandCenterPage() {
  const session = MOCK_SESSION.audit_session_id;
  const { data: items = [] } = useLiveActionItems(session);
  const { data: tickets = [] } = useOpenTickets(session);
  const { data: people = [] } = usePeople();
  const navigate = useNavigate();
  const now = useNow();

  const totals = attentionTotals(buildRows(items, tickets, now));
  const errors = useMemo(() => errorSummary(tickets), [tickets]);
  const { data: results = [] } = useFrontRoomResults(session);
  // 2026-11-14: 상태 칸 = Back Room과 같은 화면 단계 이름 (DB 상태 7개 대신)
  const counts = useMemo(
    () => stageCounts(items, fixingIds(tickets), new Map([...latestByItem(results)].map(([id, r]) => [id, r.result]))),
    [items, tickets, results],
  );
  const outcome = useMemo(() => resultSummary(new Map([...latestByItem(results)].map(([id, r]) => [id, outcomeOf(r)]))), [results]);
  const maxReason = Math.max(1, ...errors.reasons.map((r) => r.count));
  const toBackRoom = () => navigate("/back-room");

  return (
    <div className="flex h-full min-h-0 flex-col gap-4">
      <div className="grid shrink-0 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(340px,1fr)]">
        <Card className="flex min-h-0 flex-col gap-2 p-4">
          <Title text="Action Item" extra="15초마다 갱신 · 건별 처리는 Back Room" />
          <div className="grid flex-1 grid-cols-[minmax(0,1fr)_minmax(320px,0.4fr)] gap-3">
            <div className="flex min-w-0 flex-col gap-3">
              <div className="grid flex-1 grid-cols-4 gap-3">
                <Hero label="전체 접수" value={items.length} tone="text-sun" dark />
                {ATTENTION_META.map(({ key, label, icon: Icon, tone }) => (
                  <Hero key={key} label={label} value={totals[key]} tone={totals[key] ? tone : "text-muted"} icon={<Icon className="size-5" aria-hidden />} />
                ))}
              </div>
              {/* ③ Front Room 결과 (2026-11-11): 감사 대기 건이 감독관 앞에서 최종 어떻게 됐는지 */}
              <div className="grid flex-1 grid-cols-[1fr_1fr_2.6fr] gap-3" aria-label="Front Room 결과">
                <Outcome label="감사 완료" hint="결과 기록된 건 전체" value={outcome.done} tone="text-navy" />
                <Outcome label="PASS" value={outcome.pass} tone="text-ok" />
                <div className="flex items-stretch gap-2 rounded-lg border border-bad/40 p-1.5">
                  <div className="flex items-center px-1.5 text-xs font-bold text-bad [writing-mode:vertical-rl]">FAIL</div>
                  <div className="grid flex-1 grid-cols-2 grid-rows-2 gap-2">
                    <Outcome compact label="ALL" value={outcome.fail} tone="text-bad" />
                    <Outcome compact label="CONSIDERING" hint="분류 전" value={outcome.considering} tone="text-amber" />
                    <Outcome compact label="MINOR" value={outcome.minor} tone="text-ink" />
                    <Outcome compact label="MAJOR" value={outcome.major} tone="text-bad" />
                  </div>
                </div>
              </div>
            </div>
            <div className="flex min-w-0 flex-col rounded-xl border-2 border-line px-4 py-3">
              <span className="mb-2 text-sm font-bold">단계별 진행</span>
              <ol className="flex flex-1 flex-col justify-between" aria-label="단계별 건수">
                {counts.map(({ stage, count }, i) => (
                  <li key={stage}>
                    <div
                      title={STAGE_HELP[stage]}
                      className={cn("grid grid-cols-[24px_92px_minmax(24px,1fr)_22px_32px] items-center gap-2.5 rounded-lg px-1 py-0.5", count > 0 && "bg-navy-soft")}
                    >
                      <span className={cn("flex size-6 items-center justify-center rounded-full text-xs font-bold", count > 0 ? "bg-navy text-white" : "border-2 border-line text-muted")}>{i + 1}</span>
                      <span className={cn("whitespace-nowrap text-sm font-bold", count === 0 && "text-muted")}>
                        {stage}
                        {stage === "보완 중" && <span className="ml-1 text-[11px] font-medium text-amber">↩</span>}
                      </span>
                      <span className="h-2 overflow-hidden rounded bg-canvas" aria-hidden>
                        <span className="block h-full rounded bg-navy" style={{ width: `${items.length ? (count / items.length) * 100 : 0}%` }} />
                      </span>
                      <span className={cn("h-7 w-[22px] overflow-hidden", count === 0 && "opacity-55")}>
                        <span className="block origin-top-left scale-50">
                          <Figure actor={{ kind: "STAFF", look: count ? "WORKING" : "WAITING", carrying: count > 0 && (stage === "배정 완료" || stage === "보완 중") }} />
                        </span>
                      </span>
                      <span className={cn("text-right text-2xl font-black tabular-nums", count === 0 && "text-muted opacity-55")}>{count}</span>
                    </div>
                    {i < counts.length - 1 && (
                      <div className="flex w-[32px] justify-center text-muted" aria-hidden>
                        <svg width="10" height="11" viewBox="0 0 10 11" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M5 1v8.5M1.5 6.5 5 10l3.5-3.5" />
                        </svg>
                      </div>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </Card>
        {/* 2026-11-14 화면 피드백: 민트 대신 아래 사무실 현황의 Front Room 공간과 같은 색 (바탕 #FBE7DC · 테두리 #EB7A3C) */}
        <Card className="flex min-h-0 flex-col gap-3 border-[#EB7A3C] bg-front-soft p-4">
          <Title
            text="Error item"
            extra={
              <button type="button" className="underline" onClick={toBackRoom}>
                Back Room Error 탭에서 보완 →
              </button>
            }
          />
          <div className="flex items-end gap-4 rounded-xl bg-surface px-4 py-2">
            <div className={cn("text-6xl font-bold tabular-nums leading-none", errors.items ? "text-bad" : "text-muted")}>
              {errors.items}
              <span className="ml-1 text-base font-normal text-muted">건</span>
            </div>
            <div className="pb-1 text-xs text-muted">건당 대표 사유 1개로 셉니다</div>
          </div>
          <div className="flex min-h-0 flex-1 flex-col rounded-xl bg-surface px-4 py-3">
            <div className="mb-2 text-sm font-bold">사유별 건수</div>
            <ul className="flex flex-1 flex-col justify-around gap-1">
              {errors.reasons.map(({ code, label, help, count }) => (
                <li key={code} className={cn("grid grid-cols-[76px_minmax(0,1fr)_56px_32px] items-center gap-2", count === 0 && "opacity-55")}>
                  <span className="text-sm font-medium">{label}</span>
                  <span className="truncate text-[11px] text-muted" title={help}>{help}</span>
                  <span className="h-2 overflow-hidden rounded bg-canvas" aria-hidden>
                    <span className="block h-full rounded bg-bad" style={{ width: `${(count / maxReason) * 100}%` }} />
                  </span>
                  <span className="text-right text-xl font-bold tabular-nums">{count}</span>
                </li>
              ))}
            </ul>
          </div>
        </Card>
      </div>
      <OfficeFloorCard sessionId={session} items={items} people={people} />
    </div>
  );
}

function Title({ text, extra }: { text: string; extra: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <h2 className="text-lg font-black">{text}</h2>
      <span className="text-xs text-muted">{extra}</span>
    </div>
  );
}

/** value가 null이면 아직 기능이 없음 → '—' (0건으로 오해하지 않게).
 *  숫자는 text-6xl (2026-11-14 화면 피드백). compact = FAIL 2×2 칸: 이름과 숫자를 한 줄에 (2026-11-16) */
function Outcome({ label, hint, value, tone, compact }: { label: string; hint?: string; value: number | null; tone: string; compact?: boolean }) {
  if (compact)
    return (
      <div className={cn("flex min-w-0 items-center justify-between gap-2 rounded-xl border-2 border-line px-3 py-1", (value === 0 || value === null) && "opacity-55")} title={hint}>
        <span className="min-w-0 truncate text-sm font-bold leading-tight">
          {label}
          {hint && <span className="block truncate text-[10px] font-normal text-muted">{hint}</span>}
        </span>
        <span className={cn("text-4xl font-black tabular-nums leading-none", value ? tone : "text-muted")}>{value ?? "—"}</span>
      </div>
    );
  return (
    <div className={cn("flex min-w-0 flex-col justify-between gap-1 rounded-xl border-2 border-line px-3 py-2", (value === 0 || value === null) && "opacity-55")} title={hint}>
      <span className="min-w-0 truncate text-sm font-bold leading-tight">
        {label}
        {hint && <span className="block truncate text-[10px] font-normal text-muted">{hint}</span>}
      </span>
      <span className={cn("self-end text-6xl font-black tabular-nums leading-none", value ? tone : "text-muted")}>{value ?? "—"}</span>
    </div>
  );
}

function Hero(props: { label: string; value: number; tone: string; icon?: React.ReactNode; dark?: boolean }) {
  const { label, value, tone, icon, dark } = props;
  return (
    <div className={cn("flex flex-col justify-between rounded-xl border-2 px-4 py-2", dark ? "border-navy bg-navy text-canvas" : "border-line")}>
      <span className={cn("flex items-center gap-1.5 text-sm font-bold", icon ? tone : dark ? "text-canvas" : "text-ink")}>
        {icon}
        {label}
      </span>
      <span className={cn("text-[80px] font-black tabular-nums leading-none", tone)}>{value}</span>
    </div>
  );
}
