// 모든 화면 하단에 깔리는 "Back Room · 복도 · Front Room" 한 줄 현황.
// ⚠️ MOCK 데이터 사용 중. 실시간 갱신(SSE) 연결은 미구현.
import { User } from "lucide-react";
import { MOCK_PEOPLE } from "@/mocks";
import type { RoomLocation } from "@/mocks";
import { cn } from "@/shared/lib/utils";

const zones: { key: RoomLocation; label: string; cls: string }[] = [
  { key: "BACK_ROOM", label: "BACK ROOM", cls: "bg-navy-soft text-navy" },
  { key: "HALLWAY", label: "복도", cls: "bg-canvas text-muted" },
  { key: "FRONT_ROOM", label: "FRONT ROOM", cls: "bg-front-soft text-front" },
];

function Chip({ p }: { p: (typeof MOCK_PEOPLE)[number] }) {
  const active = p.location === "FRONT_ROOM";
  return (
    <div className={cn("flex items-center gap-2 rounded-lg border bg-surface px-2.5 py-1.5", active ? "border-front" : "border-line")}>
      <User className={cn("size-4", active ? "text-front" : "text-muted")} />
      <div className="leading-tight">
        <div className="text-xs font-medium">{p.name}</div>
        <div className={cn("text-[11px]", active ? "text-front" : "text-muted")}>
          {active && "● "}
          {p.activity}
        </div>
      </div>
    </div>
  );
}

export function RoomStatusBar() {
  return (
    <div className="grid grid-cols-[2fr_1fr_1.4fr] gap-2 border-t border-line bg-surface px-4 py-3">
      {zones.map((z) => (
        <div key={z.key} className="min-w-0">
          <div className={cn("mb-1.5 inline-block rounded px-1.5 py-0.5 text-[10px] font-bold tracking-wider", z.cls)}>{z.label}</div>
          <div className="flex flex-wrap gap-1.5">
            {MOCK_PEOPLE.filter((p) => p.location === z.key).map((p) => <Chip key={p.id} p={p} />)}
          </div>
        </div>
      ))}
    </div>
  );
}
