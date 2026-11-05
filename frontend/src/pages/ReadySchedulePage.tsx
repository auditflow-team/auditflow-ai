// Ready & Schedule (ADR-007 9단계, 담당: 유수환 / 알림: 최윤지). API TBD → MOCK
import { useState } from "react";
import { Card } from "@/shared/ui/card";
import { ScheduleGrid } from "@/features/schedule/ScheduleGrid";
import { MOCK_SCHEDULE, MOCK_SESSION } from "@/mocks";
import { cn } from "@/shared/lib/utils";

export function ReadySchedulePage() {
  const [day, setDay] = useState(MOCK_SESSION.day);
  return (
    <Card className="p-4">
      <div className="mb-4 flex items-center gap-1">
        {[1, 2, 3, 4, 5].map((d) => (
          <button key={d} onClick={() => setDay(d)} className={cn("rounded-md px-3 py-1.5 text-sm", d === day ? "bg-navy text-white" : "hover:bg-canvas")}>Day {d}</button>
        ))}
        <div className="ml-auto flex gap-3 text-xs text-muted">
          <span className="flex items-center gap-1"><i className="size-3 rounded-sm border border-navy/30 bg-navy-soft" />고정 일정</span>
          <span className="flex items-center gap-1"><i className="size-3 rounded-sm border border-dashed border-amber bg-amber-soft" />새로 배치</span>
        </div>
      </div>
      {day === MOCK_SESSION.day ? <ScheduleGrid slots={MOCK_SCHEDULE} now={MOCK_SESSION.now} /> : <div className="py-16 text-center text-sm text-muted">Day {day} 일정 없음 (MOCK)</div>}
    </Card>
  );
}
