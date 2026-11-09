// Command Center 하단 "사무실 현황" 카드 (담당: 유수환). 데이터 → scene → OfficeFloor.
// 실제 시각 기준, 15초마다 데이터와 시계를 다시 읽습니다. MOCK 모드에서만 시간을 빨리 돌리는 "시연 재생"이 있습니다.
import { useEffect, useMemo, useState } from "react";
import type { ActionItem, Person } from "@/shared/contracts";
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";
import { USE_MOCK } from "@/mocks";
import { useNow } from "@/features/action-items/useNow";
import { OfficeFloor } from "./OfficeFloor";
import { FLOOR_REFRESH_MS, useAuditors, useConfirmedSlots } from "./data";
import { HALL_LEAD_MINUTES, buildScene, type ScheduleSlotLite } from "./scene";

const DEMO_TICK_MS = 250;
const DEMO_STEP_MS = 15_000; // 1초에 시연 시간 1분

/** 시연 재생 구간: 가장 이른 Action Item 일정의 (시작 - 12분) ~ (끝 + 2분) */
function demoRange(slots: readonly ScheduleSlotLite[]): [number, number] | null {
  const first = slots.filter((s) => s.kind === "ACTION_ITEM").sort((a, b) => a.starts_at.localeCompare(b.starts_at))[0];
  if (!first) return null;
  return [Date.parse(first.starts_at) - (HALL_LEAD_MINUTES + 2) * 60_000, Date.parse(first.ends_at) + 2 * 60_000];
}

export function OfficeFloorCard({ sessionId, items, people }: { sessionId: string; items: readonly ActionItem[]; people: readonly Person[] }) {
  const { data: slots = [] } = useConfirmedSlots(sessionId);
  const { data: auditors = [] } = useAuditors();
  const realNow = useNow(FLOOR_REFRESH_MS);
  const [demoNow, setDemoNow] = useState<number | null>(null);
  const range = useMemo(() => demoRange(slots), [slots]);

  useEffect(() => {
    if (demoNow === null || !range) return;
    const t = window.setTimeout(() => setDemoNow((n) => (n === null || n + DEMO_STEP_MS > range[1] ? null : n + DEMO_STEP_MS)), DEMO_TICK_MS);
    return () => window.clearTimeout(t);
  }, [demoNow, range]);

  const now = demoNow ?? realNow;
  const actors = useMemo(() => buildScene({ items, slots, people, auditors }, now), [items, slots, people, auditors, now]);
  const clock = new Date(now).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });

  return (
    <Card className="min-w-0">
      <CardHeader
        title="사무실 현황"
        extra={
          <div className="flex items-center gap-3 text-xs text-muted">
            <span>
              {demoNow !== null ? "시연 시계" : "지금"} <b className="font-semibold tabular-nums text-ink">{clock}</b> · 일정 {HALL_LEAD_MINUTES}분 전 복도 대기 · 15초마다 갱신
            </span>
            {USE_MOCK && range && (
              <Button size="sm" variant="outline" onClick={() => setDemoNow(demoNow === null ? range[0] : null)}>
                {demoNow === null ? "시연 재생" : "실제 시각으로"}
              </Button>
            )}
          </div>
        }
      />
      <div className="p-3">
        <OfficeFloor actors={actors} />
        <div className="mt-2 flex flex-wrap gap-3 text-xs text-muted">
          <Legend color="#8BBF5A" text="담당자 일하는 중" />
          <Legend color="#A9CF85" text="담당자 대기" />
          <Legend color="#3C5A8C" text="책임자" />
          <Legend color="#F08A3C" text="이동·제시 중" />
          <span>모자·줄무늬 = 감사관 · 서류 상자 = 수집 중</span>
        </div>
      </div>
    </Card>
  );
}

function Legend({ color, text }: { color: string; text: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <span className="inline-block size-2.5 rounded-sm" style={{ background: color }} />
      {text}
    </span>
  );
}
