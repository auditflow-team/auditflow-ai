// QA Head 감사 종료 카드 (화면: 유수환 / API·판단: 신예림, contracts §3.5)
// 미완료 목록은 화면이 미리 보여 주기만 하고, 종료 가능 여부는 서버가 다시 판단합니다.
// 2026-11-14 화면 피드백: 제목 '감사 종료', 감사 결과 미처리(결과 없음 · Pass/Fail 미지정 · Fail Major/Minor 미지정)도 함께 보여 줌,
//   ZIP Export는 설명 없이 아이콘 버튼만 (머리글 오른쪽). 결과 미처리는 화면 안내 — 서버 종료 판단 기준(contracts §3.5)은 그대로.
import { useMemo, useState } from "react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";
import { Badge } from "@/shared/ui/badge";
import { ApiError } from "@/shared/api/client";
import { useCurrentActorOption } from "@/app/actor";
import { STATUS_LABEL } from "@/features/action-items/ActionStatusBadge";
import { personName, usePeople } from "@/features/action-items/people";
import { useLiveActionItems, useOpenTickets } from "@/features/command-center/hooks";
import { useCloseSession, useClosedInfo } from "./api";
import { latestByItem, outcomeOf, useFrontRoomResults } from "@/features/front-room/results";
import { RESULT_PENDING_LABEL, closeBody, hasIncomplete, incompletePreview, resultPending } from "./logic";
import { ZipIconButton } from "./ZipIconButton";

const SHOW = 8;
const when = (iso: string) => new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

export function CloseSessionCard({ sessionId }: { sessionId: string }) {
  const { actor } = useCurrentActorOption();
  const isHead = actor.role === "QA_HEAD";
  const { data: closed, isLoading } = useClosedInfo(sessionId);
  const { data: items = [] } = useLiveActionItems(sessionId);
  const { data: tickets = [] } = useOpenTickets(sessionId);
  const { data: people = [] } = usePeople();
  const close = useCloseSession(sessionId);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(false);
  const [inputError, setInputError] = useState<string | null>(null);

  const { data: results = [] } = useFrontRoomResults(sessionId);
  const preview = incompletePreview(items, tickets);
  const pending = useMemo(() => resultPending(items, new Map([...latestByItem(results)].map(([id, r]) => [id, outcomeOf(r)]))), [items, results]);
  const incomplete = hasIncomplete(preview) || pending.length > 0;
  const serverError = close.error instanceof ApiError ? close.error.message : close.error ? "종료하지 못했습니다. 다시 시도해 주세요" : null;

  function submit() {
    if (incomplete && !ack) return setInputError("미완료를 확인했다는 항목에 체크해 주세요");
    if (incomplete && !reason.trim()) return setInputError("미완료가 있어 종료 사유가 필요합니다");
    const body = closeBody(preview, reason);
    if ("error" in body) return setInputError(body.error);
    setInputError(null);
    close.mutate(body, { onSuccess: () => setOpen(false) });
  }

  return (
    <Card>
      <CardHeader
        title="감사 종료"
        extra={
          <div className="flex items-center gap-2">
            {closed ? <Badge tone="neutral">종료됨</Badge> : <Badge tone="navy">진행 중</Badge>}
            <ZipIconButton sessionId={sessionId} />
          </div>
        }
      />
      <div className="space-y-3 p-4 text-sm">
        <p className="text-xs text-muted">감사 종료 ≠ 문서 공개 승인. 종료해도 미승인 문서는 공개되지 않습니다.</p>

        {isLoading ? (
          <p className="text-muted">불러오는 중…</p>
        ) : closed ? (
          <div className="space-y-1 rounded-lg bg-canvas p-3">
            <div>
              <span className="font-semibold">{when(closed.closed_at)}</span> · {personName(people, closed.closed_by) ?? closed.closed_by} 종료
            </div>
            {closed.incomplete_count > 0 && <div className="text-amber">미완료 {closed.incomplete_count}건을 확인하고 종료</div>}
            {closed.reason && <div className="text-muted">사유: {closed.reason}</div>}
          </div>
        ) : (
          <>
            <div className="flex gap-2">
              <Badge tone={preview.items.length ? "amber" : "ok"}>미완료 Action Item {preview.items.length}건</Badge>
              <Badge tone={preview.openTicketCount ? "bad" : "ok"}>열린 Error {preview.openTicketCount}건</Badge>
              <Badge tone={pending.length ? "amber" : "ok"}>감사 결과 미처리 {pending.length}건</Badge>
            </div>
            {preview.items.length > 0 && (
              <ul className="space-y-0.5 text-xs">
                {preview.items.slice(0, SHOW).map((i) => (
                  <li key={i.id}>
                    <span className="font-semibold">{i.display_no ?? "번호 없음"}</span> {i.title} · {STATUS_LABEL[i.status]}
                  </li>
                ))}
                {preview.items.length > SHOW && <li className="text-muted">외 {preview.items.length - SHOW}건</li>}
              </ul>
            )}
            {pending.length > 0 && (
              <ul className="space-y-0.5 text-xs" aria-label="감사 결과 미처리">
                {pending.slice(0, SHOW).map(({ item: i, reason: r }) => (
                  <li key={i.id}>
                    <span className="font-semibold">{i.display_no ?? "번호 없음"}</span> {i.title} · <span className="text-amber">{RESULT_PENDING_LABEL[r]}</span>
                  </li>
                ))}
                {pending.length > SHOW && <li className="text-muted">외 {pending.length - SHOW}건</li>}
              </ul>
            )}

            {!isHead ? (
              <p className="text-xs text-muted">감사 종료는 QA Head(최현우 / QA_HEAD)만 할 수 있습니다</p>
            ) : !open ? (
              <Button onClick={() => { setOpen(true); close.reset(); }}>감사 종료…</Button>
            ) : (
              <div className="space-y-2 rounded-lg border border-line p-3">
                {incomplete && (
                  <label className="flex items-start gap-2 text-xs">
                    <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="mt-0.5" />
                    위 미완료를 확인했고, 그대로 종료합니다 (종료 기록에 목록이 남습니다)
                  </label>
                )}
                <label className="block text-xs text-muted">
                  종료 사유 {incomplete ? "(필수)" : "(선택)"}
                  <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} className="mt-1 w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm text-ink" />
                </label>
                {(inputError || serverError) && <p className="text-xs text-bad" role="alert">{inputError ?? serverError}</p>}
                <div className="flex justify-end gap-2">
                  <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>닫기</Button>
                  <Button variant="danger" size="sm" onClick={submit} disabled={close.isPending}>{close.isPending ? "종료 중…" : "감사 종료"}</Button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
