import { useEffect, useState, type FormEvent } from "react";
import type { ActionItem, ActorContext } from "@/shared/contracts";
import { usePeople, useReassignActionItem } from "./hooks";

export function ReassignActionItemDialog({
  item,
  actor,
  onClose,
}: {
  item: ActionItem;
  actor: ActorContext;
  onClose: () => void;
}) {
  const peopleQuery = usePeople();
  const mutation = useReassignActionItem();
  const [newAssigneeId, setNewAssigneeId] = useState("");
  const [reason, setReason] = useState("");
  const [formError, setFormError] = useState("");

  const people = peopleQuery.data ?? [];
  const currentAssignee = people.find((person) => person.person_id === item.assignee_id);
  const currentReviewer = people.find((person) => person.person_id === item.reviewer_id);
  const leadOnlyReviewerRepair =
    actor.role === "BACK_ROOM_LEAD" && currentAssignee?.active === true && currentReviewer?.active !== true;
  const candidates = people.filter(
    (person) =>
      person.active &&
      person.roles.includes("ASSIGNEE") &&
      person.department_code === item.department_codes[0] &&
      person.person_id !== item.assignee_id,
  );

  useEffect(() => {
    if (leadOnlyReviewerRepair) {
      setNewAssigneeId("");
      return;
    }
    if (!candidates.some((person) => person.person_id === newAssigneeId)) {
      setNewAssigneeId(candidates[0]?.person_id ?? "");
    }
  }, [candidates, leadOnlyReviewerRepair, newAssigneeId]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError("");
    const trimmedReason = reason.trim();
    if (!trimmedReason) {
      setFormError("변경 사유를 입력해 주세요.");
      return;
    }
    if (!leadOnlyReviewerRepair && !newAssigneeId) {
      setFormError("같은 부서의 활성 담당자를 선택해 주세요.");
      return;
    }
    try {
      await mutation.mutateAsync({
        id: item.id,
        new_assignee_id: leadOnlyReviewerRepair ? null : newAssigneeId,
        reason: trimmedReason,
        ...(typeof item.row_version === "number" ? { expected_row_version: item.row_version } : {}),
      });
      onClose();
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "담당자 변경에 실패했습니다.");
    }
  };

  const busy = peopleQuery.isLoading || mutation.isPending;
  const loadError = peopleQuery.error instanceof Error ? peopleQuery.error.message : "인원 목록을 불러오지 못했습니다.";

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4"
      onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      <section role="dialog" aria-modal="true" aria-labelledby="reassign-title" className="w-full max-w-md rounded-xl border border-line bg-surface p-5 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-medium text-muted">Action Item {item.display_no ?? ""}</p>
            <h2 id="reassign-title" className="mt-1 text-lg font-semibold text-navy">담당자 변경</h2>
          </div>
          <button type="button" aria-label="창 닫기" onClick={onClose} className="rounded-md px-2 py-1 text-muted hover:bg-canvas">닫기</button>
        </div>

        {leadOnlyReviewerRepair ? (
          <p className="mt-4 rounded-lg bg-amber-soft/50 p-3 text-sm text-ink">
            현재 담당자는 활성 상태입니다. 담당자는 유지하고 비활성 책임자만 담당자의 등록 책임자로 다시 지정합니다.
          </p>
        ) : (
          <div className="mt-4">
            <label htmlFor="reassign-person" className="mb-1 block text-sm font-medium">새 담당자</label>
            <select
              id="reassign-person"
              value={newAssigneeId}
              onChange={(event) => setNewAssigneeId(event.target.value)}
              disabled={busy || peopleQuery.isError || candidates.length === 0}
              required
              className="w-full rounded-md border border-line bg-white px-3 py-2 text-sm"
            >
              {candidates.length === 0 ? <option value="">선택 가능한 담당자가 없습니다</option> : candidates.map((person) => (
                <option key={person.person_id} value={person.person_id}>
                  {person.name} · {person.department_code}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-muted">활성 상태이며 같은 부서의 ASSIGNEE 역할을 가진 인원만 표시됩니다.</p>
          </div>
        )}

        <form onSubmit={submit} className="mt-4 space-y-3">
          <div>
            <label htmlFor="reassign-reason" className="mb-1 block text-sm font-medium">변경 사유 <span className="text-bad">*</span></label>
            <textarea
              id="reassign-reason"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              maxLength={500}
              required
              rows={3}
              placeholder="예: 해당 기간 담당자 부재로 업무를 인계합니다."
              className="w-full resize-y rounded-md border border-line bg-white px-3 py-2 text-sm"
            />
            <p className="mt-1 text-right text-xs text-muted">{reason.length}/500</p>
          </div>

          {peopleQuery.isLoading && <p className="text-xs text-muted">인원 목록을 불러오는 중…</p>}
          {peopleQuery.isError && <p role="alert" className="text-sm text-bad">{loadError}</p>}
          {!!formError && <p role="alert" className="text-sm text-bad">{formError}</p>}

          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={onClose} className="rounded-md border border-line px-3 py-2 text-sm hover:bg-canvas">취소</button>
            <button
              type="submit"
              disabled={busy || peopleQuery.isError || (!leadOnlyReviewerRepair && candidates.length === 0)}
              className="rounded-md bg-navy px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
            >
              {mutation.isPending ? "변경 중…" : "변경 적용"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
