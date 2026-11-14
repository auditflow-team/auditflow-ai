// 반려·오류 등록 사유 창 (담당: 유수환, 2026-11-13). 브라우저 입력창(window.prompt) 대신 7가지 중 하나만 고릅니다.
// ETC를 고르면 옆 칸에 사유를 적어야 확인할 수 있습니다. 반려 판정·티켓 생성은 서버가 합니다.
import { useEffect, useId, useState } from "react";
import { Button } from "@/shared/ui/button";
import { cn } from "@/shared/lib/utils";
import { REJECT_REASONS, rejectReasonText, type RejectReason } from "./rejectReasons";

export function RejectReasonDialog({ title, onConfirm, onClose, heading = "반려 사유", confirmLabel = "반려" }: {
  title: string;
  onConfirm: (reason: string) => void;
  onClose: () => void;
  heading?: string;
  confirmLabel?: string;
}) {
  const titleId = useId();
  const [choice, setChoice] = useState<RejectReason | null>(null);
  const [etc, setEtc] = useState("");
  const reason = choice ? rejectReasonText(choice, etc) : null;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="w-full max-w-md space-y-3 rounded-xl border border-line bg-surface p-5 shadow-lg"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={titleId} className="text-base font-semibold">{heading}</h2>
        <p className="text-sm">{title}</p>
        <div role="radiogroup" aria-label={heading} className="space-y-1.5">
          {REJECT_REASONS.map((r) => (
            <label key={r} className={cn("flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm", choice === r ? "border-navy bg-navy-soft" : "border-line")}>
              <input type="radio" name="reject-reason" value={r} checked={choice === r} onChange={() => setChoice(r)} />
              <span className="w-20 shrink-0">{r}</span>
              {r === "ETC" && (
                <input
                  aria-label="ETC 사유"
                  value={etc}
                  onChange={(e) => setEtc(e.target.value)}
                  onFocus={() => setChoice("ETC")}
                  maxLength={500}
                  placeholder="사유를 적어 주세요"
                  className="h-7 min-w-0 flex-1 rounded-md border border-line bg-surface px-2 text-sm"
                />
              )}
            </label>
          ))}
        </div>
        {choice === "ETC" && !reason && <p className="text-xs text-bad">ETC는 사유를 적어야 {confirmLabel}할 수 있습니다.</p>}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>취소</Button>
          <Button variant="danger" disabled={!reason} onClick={() => reason && onConfirm(reason)}>{confirmLabel}</Button>
        </div>
      </div>
    </div>
  );
}
