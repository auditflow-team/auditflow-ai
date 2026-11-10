// 확정 일정 취소 창 (담당: 유수환, contracts §3.4). 사유 필수 → 서버가 SCHEDULE_CANCELLED 기록 · 알림 예약 취소.
// 시간을 바꾸려면 취소 후 새로 배치합니다.
import { useEffect, useId, useState } from "react";
import { ApiError } from "@/shared/api/client";
import { Button } from "@/shared/ui/button";
import { useCancelSlot } from "./api";
import { hhmm, kstMinutes, slotMinutes, type ScheduleSlot } from "./logic";

export function CancelSlotDialog({ slot, auditorName, onClose }: { slot: ScheduleSlot; auditorName: string; onClose: () => void }) {
  const titleId = useId();
  const reasonId = useId();
  const [reason, setReason] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const cancel = useCancelSlot();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function submit() {
    if (!reason.trim()) return setInputError("취소 사유를 적어 주세요");
    setInputError(null);
    cancel.mutate({ id: slot.id, reason: reason.trim() }, { onSuccess: onClose });
  }

  const serverError = cancel.error instanceof ApiError ? cancel.error.message : cancel.error ? "취소하지 못했습니다. 다시 시도해 주세요" : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} className="w-full max-w-md space-y-3 rounded-xl border border-line bg-surface p-5 shadow-lg" onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId} className="text-base font-semibold">일정 취소</h2>
        <p className="text-sm">
          {auditorName} · {hhmm(kstMinutes(slot.starts_at))} ({slotMinutes(slot)}분) · {slot.label}
        </p>
        <p className="text-xs text-muted">취소하면 T-30·T-10 알림도 보내지 않습니다. 시간을 바꾸려면 취소 후 다시 배치하세요.</p>
        <label htmlFor={reasonId} className="block text-xs text-muted">취소 사유 (필수)</label>
        <textarea id={reasonId} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} rows={3} autoFocus className="w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm" />
        {(inputError || serverError) && <p className="text-xs text-bad" role="alert">{inputError ?? serverError}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>닫기</Button>
          <Button variant="danger" onClick={submit} disabled={cancel.isPending}>{cancel.isPending ? "취소 중…" : "일정 취소"}</Button>
        </div>
      </div>
    </div>
  );
}
