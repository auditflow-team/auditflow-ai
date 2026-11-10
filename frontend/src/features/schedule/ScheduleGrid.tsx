// Schedule: 감사관별 열 · 10분 단위 칸 · Action Item 리뷰는 주황 점선 · 현재 시각 빨간 선 (KST로 그림)
import type { Auditor } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { gridRange, hhmm, kstMinutes, slotMinutes, type ScheduleSlot } from "./logic";

const ROW_PX = 14; // 10분 = 14px

const kindCls: Record<ScheduleSlot["kind"], string> = {
  FIXED: "bg-navy-soft border-navy/30 text-navy",
  ACTION_ITEM: "bg-amber-soft border-amber border-dashed text-ink",
  BREAK: "bg-canvas border-line text-muted",
};

interface Props {
  auditors: readonly Auditor[];
  slots: readonly ScheduleSlot[]; // 그 날의 확정 칸
  /** 오늘이면 현재 시각(분, KST). 다른 날이면 null */
  nowMin: number | null;
  /** Action Item 칸을 누를 수 있을 때 (일정 담당자 → 취소) */
  onPick?: (slot: ScheduleSlot) => void;
}

export function ScheduleGrid({ auditors, slots, nowMin, onPick }: Props) {
  const { start, end } = gridRange(slots);
  const y = (min: number) => ((min - start) / 10) * ROW_PX;
  const hours: number[] = [];
  for (let m = start; m <= end; m += 30) hours.push(m);
  const height = y(end);
  const showNow = nowMin !== null && nowMin >= start && nowMin <= end;

  return (
    <div className="grid gap-x-3" style={{ gridTemplateColumns: `56px repeat(${Math.max(auditors.length, 1)}, minmax(0, 1fr))` }}>
      <div />
      {auditors.map((a) => <div key={a.auditor_id} className="pb-2 text-sm font-semibold">{a.name}</div>)}

      <div className="relative" style={{ height }}>
        {hours.map((m) => (
          <div key={m} className="absolute -translate-y-1/2 text-xs text-muted" style={{ top: y(m) }}>{hhmm(m)}</div>
        ))}
      </div>

      {auditors.map((a) => (
        <div key={a.auditor_id} className="relative rounded-lg border border-line bg-surface" style={{ height }}>
          {hours.map((m) => <div key={m} className="absolute inset-x-0 border-t border-line/60" style={{ top: y(m) }} />)}
          {slots.filter((s) => s.auditor_id === a.auditor_id).map((s) => {
            const min = slotMinutes(s);
            const pickable = !!onPick && s.kind === "ACTION_ITEM";
            const body = (
              <>
                <span className="font-medium">{hhmm(kstMinutes(s.starts_at))}</span> {s.label}
                {s.kind === "FIXED" && " (고정)"} · {min}분
              </>
            );
            const cls = cn("absolute inset-x-1.5 overflow-hidden rounded-md border px-2 py-1 text-left text-xs", kindCls[s.kind]);
            const style = { top: y(kstMinutes(s.starts_at)) + 1, height: Math.max((min / 10) * ROW_PX - 2, 12) };
            return pickable ? (
              <button key={s.id} type="button" onClick={() => onPick?.(s)} className={cn(cls, "hover:ring-2 hover:ring-amber/60")} style={style} title="눌러서 일정 취소">
                {body}
              </button>
            ) : (
              <div key={s.id} className={cls} style={style}>{body}</div>
            );
          })}
          {nowMin !== null && showNow && (
            <div className="absolute inset-x-0 z-10 border-t-2 border-bad" style={{ top: y(nowMin) }}>
              <span className="absolute -top-2.5 right-1 rounded bg-bad px-1 text-[10px] text-white">{hhmm(nowMin)}</span>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
