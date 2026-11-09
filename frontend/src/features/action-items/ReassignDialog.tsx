// 담당자 변경 창 (담당: 유수환). contracts §3.1 P5 — 담당자 본인, 또는 비활성 인원이 있을 때 Back Room Lead.
// 목록은 인원 조회 API(읽기 전용)로 만들고, 실제로 바꿀 수 있는지는 서버가 다시 확인합니다.
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/shared/ui/button";
import type { ActionItem, Person } from "@/shared/contracts";
import { ApiError } from "@/shared/api/client";
import { departmentLabel } from "@/mocks/masterData.mock";
import { useReassignActionItem } from "./hooks";
import { personName, reassignCandidates } from "./people";

interface Props {
  item: ActionItem;
  people: readonly Person[];
  mode: "SELF" | "LEAD";
  onClose: () => void;
}

export function ReassignDialog({ item, people, mode, onClose }: Props) {
  const titleId = useId();
  const reasonId = useId();
  const firstRef = useRef<HTMLButtonElement>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const reassign = useReassignActionItem();

  const assigneeActive = people.find((p) => p.person_id === item.assignee_id)?.active ?? false;
  // Lead이고 담당자가 활성 = 책임자만 비활성 → 담당자는 그대로, 책임자만 다시 지정
  const reviewerOnly = mode === "LEAD" && assigneeActive;
  const candidates = reviewerOnly ? [] : reassignCandidates(people, item);
  const label = item.display_no ?? item.title;
  const dept = item.department_codes[0];
  const registeredReviewer = personName(people, people.find((p) => p.person_id === item.assignee_id)?.reviewer_id);

  useEffect(() => {
    firstRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function submit() {
    if (!reviewerOnly && !picked) return setInputError("새 담당자를 골라 주세요");
    if (!reason.trim()) return setInputError("변경 사유를 적어 주세요");
    setInputError(null);
    reassign.mutate(
      { id: item.id, body: { new_assignee_id: reviewerOnly ? null : picked, reason: reason.trim(), expected_row_version: item.row_version } },
      { onSuccess: onClose },
    );
  }

  const serverError = reassign.error instanceof ApiError ? reassign.error.message : reassign.error ? "변경하지 못했습니다. 다시 시도해 주세요" : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="w-full max-w-md space-y-3 rounded-xl border border-line bg-surface p-5 shadow-lg"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={titleId} className="text-base font-semibold">
          {label} {mode === "SELF" ? "담당자 변경" : reviewerOnly ? "책임자 다시 지정" : "재배정"}
        </h2>

        {reviewerOnly ? (
          <p className="text-sm text-muted">
            책임자가 비활성입니다. 담당자({personName(people, item.assignee_id)})는 그대로 두고, 책임자를 담당자의 등록 책임자
            {registeredReviewer ? `(${registeredReviewer})` : ""}로 다시 지정합니다.
          </p>
        ) : (
          <>
            <p className="text-sm text-muted">
              {dept ? departmentLabel(dept) : "같은 부서"}의 활성 담당자만 보입니다. 책임자는 새 담당자의 등록 책임자로 자동으로 바뀝니다.
            </p>
            <div className="space-y-1.5" role="radiogroup" aria-label="새 담당자">
              <div className="flex items-center justify-between rounded-lg bg-canvas px-3 py-2 text-sm text-muted">
                <span>{personName(people, item.assignee_id) ?? "담당 없음"} (지금 담당)</span>
                <span className="text-xs">{mode === "LEAD" ? "비활성" : "현재"}</span>
              </div>
              {candidates.length === 0 && <p className="text-sm text-bad">고를 수 있는 같은 부서 담당자가 없습니다.</p>}
              {candidates.map((p, idx) => (
                <button
                  key={p.person_id}
                  ref={idx === 0 ? firstRef : undefined}
                  type="button"
                  role="radio"
                  aria-checked={picked === p.person_id}
                  onClick={() => setPicked(p.person_id)}
                  className={
                    "flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-sm " +
                    (picked === p.person_id ? "border-navy bg-navy-soft" : "border-line hover:bg-canvas")
                  }
                >
                  <span className="font-medium">{p.name}</span>
                  <span className="text-xs text-muted">책임자 → {personName(people, p.reviewer_id) ?? "없음"}</span>
                </button>
              ))}
            </div>
          </>
        )}

        <div className="space-y-1">
          <label htmlFor={reasonId} className="text-sm font-medium">
            변경 사유 <span className="text-bad">*</span>
          </label>
          <textarea
            id={reasonId}
            value={reason}
            maxLength={500}
            rows={2}
            onChange={(e) => {
              setReason(e.target.value);
              setInputError(null);
            }}
            placeholder="담당 범위가 아님"
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
          />
        </div>

        {(inputError || serverError) && <p className="text-sm text-bad">{inputError ?? serverError}</p>}

        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose}>
            취소
          </Button>
          <Button size="sm" onClick={submit} disabled={reassign.isPending || (!reviewerOnly && candidates.length === 0)}>
            {reassign.isPending ? "변경 중…" : reviewerOnly ? "다시 지정" : "변경하기"}
          </Button>
        </div>
      </div>
    </div>
  );
}
