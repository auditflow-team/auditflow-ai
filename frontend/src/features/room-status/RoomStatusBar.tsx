// 모든 화면 하단에 깔리는 "Back Room · 복도 · Front Room" 한 줄 현황 (담당: 유수환).
// 실제 데이터: Action Item 상태 · 확정 일정 · 인원 등록표 → office-floor/scene.ts(애니메이션과 같은 규칙).
// 15초마다 다시 읽습니다 (서버 푸시 없음). Command Center와 같은 조회라 그 화면에서는 요청이 늘지 않습니다.
import { useMemo } from "react";
import { User } from "lucide-react";
import { cn } from "@/shared/lib/utils";
import { MOCK_SESSION } from "@/mocks";
import { useNow } from "@/features/action-items/useNow";
import { usePeople } from "@/features/action-items/people";
import { useLiveActionItems } from "@/features/command-center/hooks";
import { FLOOR_REFRESH_MS, useAuditors, useConfirmedSlots } from "@/features/office-floor/data";
import { buildScene, type FloorActor, type Zone } from "@/features/office-floor/scene";
import { ZONES, byZone } from "./logic";

const ZONE_UI: Record<Zone, { label: string; cls: string }> = {
  BACK: { label: "BACK ROOM", cls: "bg-navy-soft text-navy" },
  HALL: { label: "복도", cls: "bg-canvas text-muted" },
  FRONT: { label: "FRONT ROOM", cls: "bg-front-soft text-front" },
};

function Chip({ a }: { a: FloorActor }) {
  const active = a.zone !== "BACK";
  return (
    <div className={cn("flex items-center gap-2 rounded-lg border bg-surface px-2.5 py-1.5", a.zone === "FRONT" ? "border-front" : a.zone === "HALL" ? "border-amber" : "border-line")}>
      <User className={cn("size-4", a.zone === "FRONT" ? "text-front" : a.zone === "HALL" ? "text-amber" : "text-muted")} />
      <div className="leading-tight">
        <div className="text-xs font-medium">{a.name}</div>
        <div className={cn("text-[11px]", a.zone === "FRONT" ? "text-front" : a.zone === "HALL" ? "text-amber" : "text-muted")}>
          {active && "● "}
          {a.activity}
        </div>
      </div>
    </div>
  );
}

export function RoomStatusBar() {
  const sessionId = MOCK_SESSION.audit_session_id;
  const { data: items = [] } = useLiveActionItems(sessionId);
  const { data: slots = [] } = useConfirmedSlots(sessionId);
  const { data: people = [] } = usePeople();
  const { data: auditors = [] } = useAuditors();
  const now = useNow(FLOOR_REFRESH_MS);
  const zones = useMemo(() => byZone(buildScene({ items, slots, people, auditors }, now)), [items, slots, people, auditors, now]);

  return (
    <div className="grid grid-cols-[2fr_1fr_1.4fr] gap-2 border-t border-line bg-surface px-4 py-3">
      {ZONES.map((z) => (
        <div key={z} className="min-w-0">
          <div className={cn("mb-1.5 inline-block rounded px-1.5 py-0.5 text-[10px] font-bold tracking-wider", ZONE_UI[z].cls)}>{ZONE_UI[z].label}</div>
          <div className="flex flex-wrap gap-1.5">
            {zones[z].length === 0 ? <span className="text-xs text-muted">없음</span> : zones[z].map((a) => <Chip key={a.id} a={a} />)}
          </div>
        </div>
      ))}
    </div>
  );
}
