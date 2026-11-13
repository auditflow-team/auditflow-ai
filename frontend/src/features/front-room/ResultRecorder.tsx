// Front Room 결과 기록 (담당: 유수환, contracts §5-H). 상태(AUDIT_READY)는 그대로, 결과만 이력으로 쌓습니다.
// 2026-11-13 화면 피드백: Pass·Fail만 고르고, 고르면 시각·사람·결과를 보여 주고 잠급니다. 바꾸려면 [수정]을 눌러 다시 고릅니다
// (서버 기록은 덮어쓰지 않고 새 줄로 쌓임). '대응 중' 버튼과 메모 칸은 화면에서 뺐습니다 — API 값(IN_FRONT_ROOM, memo)은 그대로입니다.
import { useState } from "react";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { ApiError } from "@/shared/api/client";
import { personName, usePeople } from "@/features/action-items/people";
import { RESULT_LABEL, RESULT_TONE, latestByItem, useFrontRoomResults, useRecordResult, type FrontRoomResultValue } from "./results";

const VALUES: FrontRoomResultValue[] = ["PASS", "FAIL"];
const clock = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });

/** 마지막 기록이 Pass·Fail이면 결과가 정해진 것 — 버튼을 잠급니다 */
export const isFinalResult = (r: { result: FrontRoomResultValue } | undefined): boolean => r?.result === "PASS" || r?.result === "FAIL";

export function ResultRecorder({ sessionId, actionItemId }: { sessionId: string; actionItemId: string }) {
  const { data: rows = [] } = useFrontRoomResults(sessionId);
  const { data: people = [] } = usePeople();
  const record = useRecordResult(sessionId);
  const [editing, setEditing] = useState(false);
  const history = rows.filter((r) => r.action_item_id === actionItemId);
  const current = latestByItem(history).get(actionItemId);
  const earlier = history.filter((r) => r.id !== current?.id).sort((a, b) => b.recorded_at.localeCompare(a.recorded_at));
  const locked = isFinalResult(current) && !editing;
  const error = record.error instanceof ApiError ? record.error.message : record.error ? "기록하지 못했습니다. 다시 시도해 주세요" : null;
  const who = (id: string) => personName(people, id) ?? id;

  const save = (result: FrontRoomResultValue) =>
    record.mutate({ action_item_id: actionItemId, result, memo: "" }, { onSuccess: () => setEditing(false) });

  return (
    <section className="shrink-0 space-y-2 rounded-lg border border-front/40 px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-semibold text-muted">Front Room 결과</h3>
        {isFinalResult(current) && current ? (
          <span className="flex items-center gap-1.5 text-sm">
            <Badge tone={RESULT_TONE[current.result]}>{RESULT_LABEL[current.result]}</Badge>
            <span className="text-muted">
              {clock(current.recorded_at)} · {who(current.recorded_by)}
            </span>
          </span>
        ) : (
          <span className="text-xs text-muted">기록 없음</span>
        )}
        <div className="ml-auto flex gap-2">
          {VALUES.map((v) => (
            <Button key={v} size="sm" variant={v === "FAIL" ? "danger" : "primary"} disabled={locked || record.isPending} onClick={() => save(v)}>
              {RESULT_LABEL[v]}
            </Button>
          ))}
          {isFinalResult(current) &&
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
      {error && <p role="alert" className="text-xs text-bad">{error}</p>}
      {earlier.length > 0 && (
        <ul className="space-y-0.5 text-xs text-muted" aria-label="이전 기록">
          {earlier.slice(0, 4).map((r) => (
            <li key={r.id}>
              {clock(r.recorded_at)} · {who(r.recorded_by)} · {RESULT_LABEL[r.result]}
              {r.memo && ` — ${r.memo}`}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
