// Ready & Schedule (ADR-007 9단계, 담당: 유수환 / 알림: 최윤지). contracts §3.4
// 일정 칸: GET /schedule-slots · 배치: POST /schedule-slots · 취소: POST /schedule-slots/{id}/cancel (SCHEDULER만)
// 시각은 한국 시간(KST)으로 그립니다. 날짜 탭 = 확정 일정이 있는 날 + 오늘.
import { useMemo, useState } from "react";
import { Card } from "@/shared/ui/card";
import { ScheduleGrid } from "@/features/schedule/ScheduleGrid";
import { PlaceSlotPanel } from "@/features/schedule/PlaceSlotPanel";
import { CancelSlotDialog } from "@/features/schedule/CancelSlotDialog";
import { useScheduleItems, useSlots } from "@/features/schedule/api";
import { dayLabel, dayTabs, kstDay, kstMinutes, readyToPlace, slotsOnDay, visibleSlots, type ScheduleSlot } from "@/features/schedule/logic";
import { useAuditors } from "@/features/front-room/hooks";
import { useNow } from "@/features/action-items/useNow";
import { useCurrentActorOption } from "@/app/actor";
import { MOCK_SESSION, USE_MOCK } from "@/mocks";
import { cn } from "@/shared/lib/utils";

export function ReadySchedulePage() {
  const sessionId = MOCK_SESSION.audit_session_id;
  const { data: slots = [], isError } = useSlots(sessionId);
  const { data: items = [] } = useScheduleItems(sessionId);
  const { data: auditors = [] } = useAuditors();
  const { actor } = useCurrentActorOption();
  const canPlace = actor.role === "SCHEDULER";
  const now = useNow();
  const nowIso = new Date(now).toISOString();
  const today = kstDay(nowIso);

  const tabs = useMemo(() => dayTabs(slots, nowIso), [slots, nowIso]);
  const days = tabs.map((t) => t.day);
  const [picked, setPicked] = useState<string | null>(null);
  const day = picked && days.includes(picked) ? picked : days.includes(today) ? today : days[0];
  const daySlots = visibleSlots(slotsOnDay(slots, day)); // 휴식은 그리지 않음
  const ready = readyToPlace(items, slots);
  const [cancelling, setCancelling] = useState<ScheduleSlot | null>(null);

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
      <Card className="p-4">
        <div className="mb-4 flex flex-wrap items-center gap-1">
          {tabs.map(({ day: d, no }) => (
            <button key={d} title={dayLabel(d)} onClick={() => setPicked(d)} className={cn("rounded-md px-3 py-1.5 text-sm font-semibold", d === day ? "bg-navy text-white" : "hover:bg-canvas")}>
              DAY{no}{d === today && <span className="ml-1 text-xs font-normal">· 오늘</span>}
            </button>
          ))}
          <div className="ml-auto flex gap-3 text-xs text-muted">
            <span className="flex items-center gap-1"><i className="size-3 rounded-sm border border-navy/30 bg-navy-soft" />고정 일정</span>
            <span className="flex items-center gap-1"><i className="size-3 rounded-sm border border-dashed border-amber bg-amber-soft" />Action Item 리뷰</span>
          </div>
        </div>
        {isError && <p className="mb-3 text-sm text-bad" role="alert">일정을 불러오지 못했습니다. 잠시 후 다시 시도합니다.</p>}
        <ScheduleGrid auditors={auditors} slots={daySlots} nowMin={day === today ? kstMinutes(nowIso) : null} onPick={canPlace ? setCancelling : undefined} />
        <p className="mt-3 text-xs text-muted">
          {USE_MOCK && "[MOCK] 브라우저 메모리 일정 · "}
          {canPlace ? "Action Item 칸을 누르면 취소할 수 있습니다 (시간 변경 = 취소 후 다시 배치)" : "배치·취소는 일정 담당자만 할 수 있습니다"}
        </p>
      </Card>
      <Card className="p-4">
        <PlaceSlotPanel ready={ready} auditors={auditors} slots={slots} day={day} canPlace={canPlace} />
      </Card>
      {cancelling && (
        <CancelSlotDialog
          slot={cancelling}
          auditorName={auditors.find((a) => a.auditor_id === cancelling.auditor_id)?.name ?? "감사관"}
          onClose={() => setCancelling(null)}
        />
      )}
    </div>
  );
}
