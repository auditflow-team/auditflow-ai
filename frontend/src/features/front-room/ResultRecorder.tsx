// Front Room 결과 기록 (담당: 유수환, contracts §5-H). 상태(AUDIT_READY)는 그대로, 결과만 이력으로 쌓습니다.
import { useState } from "react";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { ApiError } from "@/shared/api/client";
import { personName, usePeople } from "@/features/action-items/people";
import { RESULT_LABEL, RESULT_TONE, latestByItem, useFrontRoomResults, useRecordResult, type FrontRoomResultValue } from "./results";

const VALUES: FrontRoomResultValue[] = ["IN_FRONT_ROOM", "PASS", "FAIL"];
const clock = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });

export function ResultRecorder({ sessionId, actionItemId }: { sessionId: string; actionItemId: string }) {
  const { data: rows = [] } = useFrontRoomResults(sessionId);
  const { data: people = [] } = usePeople();
  const record = useRecordResult(sessionId);
  const [memo, setMemo] = useState("");
  const history = rows.filter((r) => r.action_item_id === actionItemId);
  const current = latestByItem(history).get(actionItemId);
  const error = record.error instanceof ApiError ? record.error.message : record.error ? "기록하지 못했습니다. 다시 시도해 주세요" : null;

  const save = (result: FrontRoomResultValue) =>
    record.mutate({ action_item_id: actionItemId, result, memo }, { onSuccess: () => setMemo("") });

  return (
    <section className="space-y-2 rounded-lg border border-front/40 p-3">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold text-muted">Front Room 결과</h3>
        {current ? <Badge tone={RESULT_TONE[current.result]}>{RESULT_LABEL[current.result]}</Badge> : <Badge>기록 없음</Badge>}
      </div>
      <input
        value={memo}
        onChange={(e) => setMemo(e.target.value)}
        maxLength={1000}
        placeholder="메모 (선택) — 예: 감독관이 3쪽 서명 확인"
        className="w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm"
      />
      <div className="flex gap-2">
        {VALUES.map((v) => (
          <Button key={v} size="sm" variant={v === "FAIL" ? "danger" : v === "PASS" ? "primary" : "outline"} disabled={record.isPending} onClick={() => save(v)}>
            {RESULT_LABEL[v]}
          </Button>
        ))}
      </div>
      {error && <p role="alert" className="text-xs text-bad">{error}</p>}
      <p className="text-[11px] text-muted">결과는 Action Item 상태가 아닙니다 (감사 대기 그대로). 기록은 덮어쓰지 않고 쌓입니다. SCRIBE 또는 그 건의 담당자만 기록합니다.</p>
      {history.length > 0 && (
        <ul className="space-y-0.5 text-xs text-muted">
          {history.slice(0, 5).map((r) => (
            <li key={r.id}>
              {clock(r.recorded_at)} · {personName(people, r.recorded_by) ?? r.recorded_by} · {RESULT_LABEL[r.result]}
              {r.memo && ` — ${r.memo}`}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
