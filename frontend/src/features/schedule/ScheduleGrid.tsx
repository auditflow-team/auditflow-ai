// Schedule: 감사관별 열 · 10분 단위 칸 · 새로 배치는 주황 점선 · 현재 시각 빨간 선
import type { MockSlot } from "@/mocks";
import { cn } from "@/shared/lib/utils";

const START = 10 * 60 + 30; // 10:30
const END = 14 * 60; // 14:00
const ROW_PX = 14; // 10분 = 14px
const toMin = (t: string) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
const y = (t: string | number) => (((typeof t === "string" ? toMin(t) : t) - START) / 10) * ROW_PX;

const kindCls = {
  FIXED: "bg-navy-soft border-navy/30 text-navy",
  NEW: "bg-amber-soft border-amber border-dashed text-ink",
  BREAK: "bg-canvas border-line text-muted",
};

export function ScheduleGrid({ slots, now }: { slots: MockSlot[]; now: string }) {
  const auditors = ["감사관 1", "감사관 2"] as const;
  const hours: number[] = [];
  for (let m = START; m <= END; m += 30) hours.push(m);
  const height = y(END);

  return (
    <div className="grid grid-cols-[56px_1fr_1fr] gap-x-3">
      <div />
      {auditors.map((a) => <div key={a} className="pb-2 text-sm font-semibold">{a}</div>)}

      <div className="relative" style={{ height }}>
        {hours.map((m) => (
          <div key={m} className="absolute -translate-y-1/2 text-xs text-muted" style={{ top: y(m) }}>
            {String(Math.floor(m / 60)).padStart(2, "0")}:{String(m % 60).padStart(2, "0")}
          </div>
        ))}
      </div>

      {auditors.map((a) => (
        <div key={a} className="relative rounded-lg border border-line bg-surface" style={{ height }}>
          {hours.map((m) => <div key={m} className="absolute inset-x-0 border-t border-line/60" style={{ top: y(m) }} />)}
          {slots.filter((s) => s.auditor === a).map((s) => (
            <div key={s.id} className={cn("absolute inset-x-1.5 rounded-md border px-2 py-1 text-xs", kindCls[s.kind])} style={{ top: y(s.start) + 1, height: (s.minutes / 10) * ROW_PX - 2 }}>
              {s.label}{s.kind === "FIXED" && " (고정)"} · {s.minutes}분
            </div>
          ))}
          <div className="absolute inset-x-0 z-10 border-t-2 border-bad" style={{ top: y(now) }}>
            <span className="absolute -top-2.5 right-1 rounded bg-bad px-1 text-[10px] text-white">{now}</span>
          </div>
        </div>
      ))}
    </div>
  );
}
