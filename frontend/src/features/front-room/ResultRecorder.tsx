// Front Room 결과 기록 (담당: 유수환, contracts §5-H). 상태(AUDIT_READY)는 그대로, 결과만 이력으로 쌓습니다.
// 2026-11-13 화면 피드백: 고르면 시각·사람·결과를 보여 주고 잠급니다. 바꾸려면 [수정]을 눌러 다시 고릅니다
// (서버 기록은 덮어쓰지 않고 새 줄로 쌓임). '대응 중' 버튼과 메모 칸은 화면에서 뺐습니다 — API 값(IN_FRONT_ROOM, memo)은 그대로입니다.
// 2026-11-14 화면 피드백:
//  - [감사 완료] 버튼 추가 (result AUDITED) — Pass/Fail을 아직 못 정했을 때. 이후 Post-Audit '감사 완료' 탭에서 Pass/Fail을 고릅니다.
//  - 기록은 QA 서기(SCRIBE)만 누를 수 있습니다. 담당자에게는 결과만 보입니다.
//    ⚠️ 화면 제한입니다 — 서버(front_room.py)는 아직 그 건의 담당자(ASSIGNEE)도 기록을 받습니다.
//  - 기록된 건은 다른 건을 고르거나 화면을 나가면 감사 대기 목록에서 빠지고 Post-Audit로 넘어갑니다 (PresentationPanel).
import { useState } from "react";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { ApiError } from "@/shared/api/client";
import { useCurrentActorOption } from "@/app/actor";
import { personName, usePeople } from "@/features/action-items/people";
import {
  OUTCOME_LABEL,
  OUTCOME_TONE,
  latestByItem,
  outcomeOf,
  recordValueOf,
  useFrontRoomResults,
  useRecordResult,
  type AuditOutcome,
  type FrontRoomResult,
  type FailSeverity,
  type FrontRoomResultValue,
} from "./results";

const CHOICES: { outcome: AuditOutcome; label: string; variant: "outline" | "primary" | "danger" }[] = [
  { outcome: "AUDITED", label: "감사 완료", variant: "outline" },
  { outcome: "PASS", label: "Pass", variant: "primary" },
  { outcome: "FAIL_CONSIDERING", label: "Fail", variant: "danger" },
];
const clock = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });

/** 마지막 기록이 감사 완료·Pass·Fail이면 결과가 정해진 것 — 버튼을 잠급니다 ('대응 중'은 예전 기록) */
export const isFinalResult = (r: { result: FrontRoomResultValue; fail_severity?: FailSeverity | null } | undefined): boolean => outcomeOf(r) !== null;

export function ResultRecorder({ sessionId, actionItemId }: { sessionId: string; actionItemId: string }) {
  const { data: rows = [] } = useFrontRoomResults(sessionId);
  const { data: people = [] } = usePeople();
  const record = useRecordResult(sessionId);
  const actor = useCurrentActorOption().actor;
  const canRecord = actor.role === "SCRIBE";
  const [editing, setEditing] = useState(false);
  const history = rows.filter((r) => r.action_item_id === actionItemId);
  const current = latestByItem(history).get(actionItemId);
  const outcome = outcomeOf(current);
  const earlier = history.filter((r) => r.id !== current?.id).sort((a, b) => b.recorded_at.localeCompare(a.recorded_at));
  const locked = !canRecord || (outcome !== null && !editing);
  const error = record.error instanceof ApiError ? record.error.message : record.error ? "기록하지 못했습니다. 다시 시도해 주세요" : null;
  const who = (id: string) => personName(people, id) ?? id;
  const labelOf = (r: FrontRoomResult) => {
    const o = outcomeOf(r);
    return o ? OUTCOME_LABEL[o] : "대응 중";
  };

  const save = (o: AuditOutcome) => record.mutate({ action_item_id: actionItemId, ...recordValueOf(o) }, { onSuccess: () => setEditing(false) });

  return (
    <section className="shrink-0 space-y-2 rounded-lg border border-front/40 px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-semibold text-muted">Front Room 결과</h3>
        {outcome && current ? (
          <span className="flex items-center gap-1.5 text-sm">
            <Badge tone={OUTCOME_TONE[outcome]}>{OUTCOME_LABEL[outcome]}</Badge>
            <span className="text-muted">
              {clock(current.recorded_at)} · {who(current.recorded_by)}
            </span>
          </span>
        ) : (
          <span className="text-xs text-muted">기록 없음</span>
        )}
        <div className="ml-auto flex gap-2">
          {CHOICES.map((c) => (
            <Button key={c.outcome} size="sm" variant={c.variant} disabled={locked || record.isPending} onClick={() => save(c.outcome)}>
              {c.label}
            </Button>
          ))}
          {canRecord &&
            outcome !== null &&
            (editing ? (
              <Button size="sm" variant="ghost" disabled={record.isPending} onClick={() => setEditing(false)}>
                취소
              </Button>
            ) : (
              <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
                수정
              </Button>
            ))}
        </div>
      </div>
      {!canRecord && <p className="text-xs text-muted">결과 기록은 QA 서기만 할 수 있습니다.</p>}
      {canRecord && outcome !== null && <p className="text-xs text-muted">다른 건을 고르거나 화면을 나가면 Post-Audit로 넘어갑니다. 이후 수정은 Post-Audit에서 합니다.</p>}
      {error && <p role="alert" className="text-xs text-bad">{error}</p>}
      {earlier.length > 0 && (
        <ul className="space-y-0.5 text-xs text-muted" aria-label="이전 기록">
          {earlier.slice(0, 4).map((r) => (
            <li key={r.id}>
              {clock(r.recorded_at)} · {who(r.recorded_by)} · {labelOf(r)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
