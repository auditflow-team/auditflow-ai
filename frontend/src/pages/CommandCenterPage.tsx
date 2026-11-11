// Command Center — 전체 Action Item 관제 대시보드 (담당: 유수환, 2026-11-11 개편)
// 한 화면에 스크롤 없이: ① Action Item(전체 접수 · 1시간 넘게 경과 · 막힌 Error · 재배정 필요 + 상태 7칸)
// ② Error item(열린 Error가 있는 건 수 + 사유 7가지별 건수) ③ 사무실 현황 애니메이션.
// 모두 읽기 전용, 15초마다 갱신. 건별 처리는 Back Room에서 합니다 (표·최근 활동은 2026-11-11에 뺌).
// 이 화면에는 사무실 현황이 있어 공통 하단 줄(RoomStatusBar)은 숨깁니다 (AppLayout).
import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { Clock, OctagonX, UserRoundX } from "lucide-react";
import { Card } from "@/shared/ui/card";
import { cn } from "@/shared/lib/utils";
import { STATUS_LABEL } from "@/features/action-items/ActionStatusBadge";
import { useNow } from "@/features/action-items/useNow";
import { usePeople } from "@/features/action-items/people";
import { useLiveActionItems, useOpenTickets } from "@/features/command-center/hooks";
import { attentionTotals, buildRows, pipelineCounts, type Attention } from "@/features/command-center/logic";
import { STATUS_HELP, errorSummary } from "@/features/command-center/dashboard";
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
  const counts = pipelineCounts(items);
  const errors = useMemo(() => errorSummary(tickets), [tickets]);
  const maxReason = Math.max(1, ...errors.reasons.map((r) => r.count));
  const toBackRoom = () => navigate("/back-room");

  return (
    <div className="flex h-full min-h-0 flex-col gap-4">
      <div className="grid min-h-0 flex-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(340px,1fr)]">
        <Card className="flex min-h-0 flex-col gap-3 p-4">
          <Title text="Action Item" extra="15초마다 갱신 · 건별 처리는 Back Room" />
          <div className="grid flex-1 grid-cols-4 gap-3">
            <Hero label="전체 접수" value={items.length} tone="text-navy" className="bg-navy-soft" />
            {ATTENTION_META.map(({ key, label, icon: Icon, tone }) => (
              <Hero key={key} label={label} value={totals[key]} tone={totals[key] ? tone : "text-muted"} icon={<Icon className="size-5" aria-hidden />} />
            ))}
          </div>
          <ol className="grid flex-1 grid-cols-7 gap-2" aria-label="상태별 건수">
            {counts.map(({ status, count }) => (
              <li key={status} className={cn("flex flex-col rounded-lg border border-line px-3 py-2", count === 0 && "opacity-55")}>
                <span className="text-sm font-semibold">{STATUS_LABEL[status]}</span>
                <span className="text-[10px] tracking-wide text-muted">{status}</span>
                <span className="my-auto text-5xl font-bold tabular-nums leading-none">{count}</span>
                <span className="mt-2 h-1.5 w-full overflow-hidden rounded bg-canvas" aria-hidden>
                  <span className="block h-full rounded bg-navy" style={{ width: `${items.length ? (count / items.length) * 100 : 0}%` }} />
                </span>
                <span className="mt-1.5 text-[11px] leading-snug text-muted">{STATUS_HELP[status]}</span>
              </li>
            ))}
          </ol>
        </Card>
        <Card className="flex min-h-0 flex-col gap-3 p-4">
          <Title
            text="Error item"
            extra={
              <button type="button" className="underline" onClick={toBackRoom}>
                Back Room Error 탭에서 보완 →
              </button>
            }
          />
          <div className="flex items-end gap-4 rounded-lg border border-line px-4 py-2">
            <div>
              <div className="text-sm font-medium">Error item</div>
              <div className={cn("text-5xl font-bold tabular-nums leading-none", errors.items ? "text-bad" : "text-muted")}>
                {errors.items}
                <span className="ml-1 text-base font-normal text-muted">건</span>
              </div>
            </div>
            <div className="pb-1 text-xs text-muted">열린 Error {errors.openTickets}개 (한 건에 여러 개일 수 있음)</div>
          </div>
          <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-line px-4 py-3">
            <div className="mb-2 text-sm font-medium">사유별 건수</div>
            <ul className="flex flex-1 flex-col justify-around gap-1">
              {errors.reasons.map(({ code, label, help, count }) => (
                <li key={code} className={cn("grid grid-cols-[76px_minmax(0,1fr)_64px_24px] items-center gap-2", count === 0 && "opacity-55")}>
                  <span className="text-sm font-medium">{label}</span>
                  <span className="truncate text-[11px] text-muted" title={help}>{help}</span>
                  <span className="h-2 overflow-hidden rounded bg-canvas" aria-hidden>
                    <span className="block h-full rounded bg-bad" style={{ width: `${(count / maxReason) * 100}%` }} />
                  </span>
                  <span className="text-right text-base font-semibold tabular-nums">{count}</span>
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
      <h2 className="text-lg font-bold">{text}</h2>
      <span className="text-xs text-muted">{extra}</span>
    </div>
  );
}

function Hero(props: { label: string; value: number; tone: string; icon?: React.ReactNode; className?: string }) {
  const { label, value, tone, icon, className } = props;
  return (
    <div className={cn("flex flex-col justify-between rounded-lg border border-line px-4 py-3", className)}>
      <span className={cn("flex items-center gap-1.5 text-sm font-medium", icon ? tone : "text-ink")}>
        {icon}
        {label}
      </span>
      <span className={cn("text-6xl font-bold tabular-nums leading-none", tone)}>
        {value}
        <span className="ml-1 text-base font-normal text-muted">건</span>
      </span>
    </div>
  );
}
