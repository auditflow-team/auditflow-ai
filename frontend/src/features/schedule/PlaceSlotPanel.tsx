// 감사 대기 목록 + 일정 배치 양식 (담당: 유수환, contracts §3.4). 배치는 일정 담당자(SCHEDULER)만.
// 겹침·중복·상태는 서버가 다시 검사합니다 (화면의 겹침 안내는 미리 알려 주기만).
import { useEffect, useState } from "react";
import type { ActionItem, Auditor } from "@/shared/contracts";
import { ApiError } from "@/shared/api/client";
import { Button } from "@/shared/ui/button";
import { cn } from "@/shared/lib/utils";
import { usePlaceSlot } from "./api";
import { dayLabel, defaultAuditorId, findOverlap, hhmm, kstMinutes, kstToIso, type ScheduleSlot } from "./logic";

const DURATIONS = [10, 20, 30, 60];
// 시작 시각 선택지: 06~21시, 10분 단위 (시간표 칸 범위와 같음)
const START_HOURS = Array.from({ length: 16 }, (_, i) => String(6 + i).padStart(2, "0"));
const START_MINUTES = ["00", "10", "20", "30", "40", "50"];

interface Props {
  ready: readonly ActionItem[];
  auditors: readonly Auditor[];
  slots: readonly ScheduleSlot[];
  day: string;
  canPlace: boolean;
}

export function PlaceSlotPanel({ ready, auditors, slots, day, canPlace }: Props) {
  const [itemId, setItemId] = useState<string | null>(null);
  const [auditorId, setAuditorId] = useState<string | null>(null);
  const [start, setStart] = useState("11:00");
  const [minutes, setMinutes] = useState(30);
  const place = usePlaceSlot();
  const item = ready.find((i) => i.id === itemId);

  useEffect(() => {
    if (itemId && !item) setItemId(null); // 다른 사람이 먼저 배치해 목록에서 빠짐
  }, [itemId, item]);

  function pick(i: ActionItem) {
    setItemId(i.id);
    setAuditorId(defaultAuditorId(i, auditors));
    place.reset();
  }

  const starts_at = kstToIso(day, start || "00:00");
  const ends_at = new Date(Date.parse(starts_at) + minutes * 60_000).toISOString();
  const overlap = auditorId ? findOverlap(slots, auditorId, starts_at, ends_at) : null;
  const serverError = place.error instanceof ApiError ? place.error.message : place.error ? "배치하지 못했습니다. 다시 시도해 주세요" : null;

  function submit() {
    if (!item || !auditorId || !start) return;
    place.mutate({ action_item_id: item.id, auditor_id: auditorId, starts_at, ends_at }, { onSuccess: () => setItemId(null) });
  }

  return (
    <div className="space-y-3">
      <div>
        <h3 className="text-sm font-semibold">QA 승인 · 일정 미배치 ({ready.length})</h3>
        <p className="text-xs text-muted">{canPlace ? "건을 고르고 감사관·시간을 정하면 바로 확정됩니다" : "일정 배치는 일정 담당자(SCHEDULER)만 할 수 있습니다"}</p>
      </div>
      {ready.length === 0 && <p className="rounded-lg bg-canvas px-3 py-4 text-center text-xs text-muted">배치할 건이 없습니다</p>}
      <ul className="space-y-1.5">
        {ready.map((i) => (
          <li key={i.id}>
            <button
              type="button"
              disabled={!canPlace}
              onClick={() => pick(i)}
              className={cn("w-full rounded-lg border px-3 py-2 text-left text-sm", i.id === itemId ? "border-navy bg-navy-soft" : "border-line hover:bg-canvas", !canPlace && "cursor-default hover:bg-transparent")}
            >
              <span className="font-semibold">{i.display_no ?? "번호 없음"}</span> {i.title}
            </button>
          </li>
        ))}
      </ul>

      {canPlace && item && (
        <div className="space-y-2 rounded-lg border border-line p-3">
          <div className="text-sm font-semibold">{item.display_no} 배치 · {dayLabel(day)}</div>
          <label className="block text-xs text-muted">
            감사관
            <select value={auditorId ?? ""} onChange={(e) => setAuditorId(e.target.value)} className="mt-1 block w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm text-ink">
              {auditors.map((a) => <option key={a.auditor_id} value={a.auditor_id}>{a.name}</option>)}
            </select>
          </label>
          <div className="flex gap-2">
            {/* 2026-11-14 화면 피드백: 오전/오후 표시 없이 6~21시 24시간제로 고른다 (분은 10분 단위) */}
            <div className="block flex-1 text-xs text-muted">
              시작 (KST)
              <div className="mt-1 flex gap-1">
                <select aria-label="시작 시" value={start.slice(0, 2)} onChange={(e) => setStart(`${e.target.value}:${start.slice(3, 5)}`)} className="block w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm text-ink">
                  {START_HOURS.map((h) => <option key={h} value={h}>{h}시</option>)}
                </select>
                <select aria-label="시작 분" value={start.slice(3, 5)} onChange={(e) => setStart(`${start.slice(0, 2)}:${e.target.value}`)} className="block w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm text-ink">
                  {START_MINUTES.map((m) => <option key={m} value={m}>{m}분</option>)}
                </select>
              </div>
            </div>
            <label className="block flex-1 text-xs text-muted">
              길이
              <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} className="mt-1 block w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm text-ink">
                {DURATIONS.map((m) => <option key={m} value={m}>{m}분</option>)}
              </select>
            </label>
          </div>
          {overlap && (
            <p className="text-xs text-amber" role="status">
              {hhmm(kstMinutes(overlap.starts_at))} "{overlap.label}"과 겹칩니다
            </p>
          )}
          {serverError && <p className="text-xs text-bad" role="alert">{serverError}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={() => setItemId(null)}>닫기</Button>
            <Button size="sm" onClick={submit} disabled={!start || !auditorId || !!overlap || place.isPending}>
              {place.isPending ? "확정 중…" : "배치·확정"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
