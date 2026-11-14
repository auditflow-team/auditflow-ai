// Front Room 대화 창: 시간순 기록 + 메시지를 감사 요청으로 등록
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { FilePlus2, Send } from "lucide-react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";
import { Badge } from "@/shared/ui/badge";
import { cn } from "@/shared/lib/utils";
import { USE_MOCK, type MockMessage } from "@/mocks";
import type { Auditor } from "@/shared/contracts";
import { useAuditors, useCreateAuditRequest, useMessages, useSendMessage } from "./hooks";

const hhmm = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });

/**
 * 2026-11-11 유수환 결정
 * - 말한 사람(Scribe/Host) 구분은 뺌: 감사장에는 Scribe가 주로 들어가지만 대타가 들어가기도 함
 * - 입력 칸 왼쪽 '요청 감사관'(누락 방지로 왼쪽, 2026-11-11)을 누르면 대화에 "감사관 A 요청 —"이 앞에 붙음. 입력 칸에는 자연어만 (감사관은 입력 뒤에 골라도 됨)
 * - 감사관을 고르고 [전송] = 감사 요청 등록까지 한 번에 ('전송 + 감사 요청 등록' 버튼은 뺌)
 * - 감사관을 고르지 않은 메시지 = 우리 쪽 메모·답변. 나중에 행에서 [감사관 A 요청 등록]으로 요청 등록 가능
 * - 서버로 보내는 요청 원문(raw_text)은 입력한 자연어 그대로 (접두어 없음)
 */
export function ChatPanel() {
  const { data: messages = [] } = useMessages();
  const send = useSendMessage();
  const register = useCreateAuditRequest();
  const { data: auditors = [] } = useAuditors();
  const [auditorId, setAuditorId] = useState<string | null>(null);
  const [text, setText] = useState("");
  const picked = auditors.find((a) => a.auditor_id === auditorId) ?? null;
  const listRef = useRef<HTMLUListElement>(null);
  const last = messages.at(-1);

  // 최신 대화가 늘 보이게: 새 메시지·등록 표시가 생기면 맨 아래로 (이전 대화는 위로 밀려 올라감)
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, last?.id, last?.audit_request_id]);

  const registerAs = (m: MockMessage, a: Auditor) => register.mutate({ message: m, auditor_id: a.auditor_id, auditor_code: a.code });

  /** 감사관을 골랐으면 전송 = 감사 요청 등록까지 (2026-11-11). 안 골랐으면 메모로만 남고, 나중에 행에서 등록 */
  async function submit() {
    const t = text.trim();
    if (!t) return;
    try {
      const m = await send.mutateAsync({ text: t, auditor_code: picked?.code ?? null });
      setText("");
      setAuditorId(null);
      if (picked) registerAs(m, picked);
    } catch {
      // 전송 실패 시 입력값 유지
    }
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <Card className="flex h-full min-h-0 flex-col">
      <CardHeader title="Front Room 대화" extra={<span className="text-xs text-muted">요청 감사관을 고르고 전송하면 감사 요청으로 등록</span>} />
      <ul ref={listRef} className="flex-1 space-y-2 overflow-auto p-4">
        {messages.map((m) => (
          <MessageRow
            key={m.id}
            m={m}
            auditors={auditors}
            pending={register.isPending && register.variables?.message.id === m.id}
            onRegister={(a) => registerAs(m, a)}
          />
        ))}
      </ul>
      {register.error && <p className="px-4 pb-2 text-xs text-bad">{(register.error as Error).message}</p>}
      {register.data?.extraction?.status === "FAILED" && (
        <p role="status" className="px-4 pb-2 text-xs text-amber">
          요청은 등록됐지만 {register.data.extraction.message ?? "자동 추출에 실패했습니다."} 오른쪽에서 Action Item을 직접 추가하세요.
        </p>
      )}
      <div className="space-y-2 border-t border-line p-3">
        {!USE_MOCK && (
          <p className="text-xs text-muted">감사 요청으로 등록한 내용은 서버에 저장됩니다. 등록하지 않은 메모는 이 브라우저에만 있습니다.</p>
        )}
        <div className="flex gap-2">
          <div className="flex w-28 shrink-0 flex-col gap-1">
            <span className="h-4 text-xs leading-4 text-muted" id="request-auditor">
              요청 감사관
            </span>
            <div role="radiogroup" aria-labelledby="request-auditor" className="flex flex-col gap-1">
              {auditors.map((a) => (
                <button
                  key={a.auditor_id}
                  role="radio"
                  aria-checked={auditorId === a.auditor_id}
                  title={`${a.name} — 다시 누르면 해제`}
                  onClick={() => setAuditorId(auditorId === a.auditor_id ? null : a.auditor_id)}
                  className={cn("rounded-md border px-2.5 py-1.5 text-sm", auditorId === a.auditor_id ? "border-front bg-front text-white" : "border-line bg-canvas text-ink hover:border-front")}
                >
                  감사관 {a.code}
                </button>
              ))}
            </div>
          </div>
          <div className="min-w-0 flex-1">
            {/* 줄 높이를 늘 확보해 감사관을 골라도 입력 칸이 밀리지 않게 (2026-11-11) */}
            <div className={cn("mb-1 h-4 text-xs leading-4", picked ? "font-semibold text-front" : "text-muted")}>
              {picked ? `감사관 ${picked.code} 요청 — 전송하면 바로 요청 등록` : "대화 메모 (요청 감사관을 고르면 감사 요청으로 등록)"}
            </div>
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKey}
              rows={3}
              placeholder="감사관 질문·요청을 자연어로 기록하세요 (Enter 전송, Shift+Enter 줄바꿈)"
              className="w-full resize-none rounded-lg border border-line px-3 py-2 text-sm outline-none focus:border-navy"
            />
          </div>
        </div>
        <div className="flex items-center justify-end gap-2">
          <span className="mr-auto text-[11px] text-muted">
            {picked ? `전송하면 감사관 ${picked.code} 요청으로 바로 등록되고 Action Item이 추출됩니다` : "감사관을 고르지 않으면 대화로만 남습니다 — 나중에 대화에서 [감사관 A 요청 등록]"}
          </span>
          <Button size="sm" variant={picked ? "primary" : "outline"} disabled={!text.trim() || send.isPending} onClick={() => submit()}>
            {picked ? <FilePlus2 className="size-4" /> : <Send className="size-4" />} {picked ? `전송 · 감사관 ${picked.code} 요청 등록` : "전송"}
          </Button>
        </div>
      </div>
    </Card>
  );
}

function MessageRow({ m, auditors, pending, onRegister }: { m: MockMessage; auditors: readonly Auditor[]; pending: boolean; onRegister: (a: Auditor) => void }) {
  // 감사관이 붙은 메시지는 그 감사관으로만, 아니면 고를 수 있게
  const choices = m.auditor_code ? auditors.filter((a) => a.code === m.auditor_code) : auditors;
  return (
    <li className={cn("group rounded-lg border p-3 text-sm", m.audit_request_id ? "border-navy/30 bg-navy-soft/30" : "border-line")}>
      <div className="mb-1 flex items-center justify-between gap-2 text-xs text-muted">
        <span>{hhmm(m.created_at)}</span>
        {m.audit_request_id ? (
          <Badge tone="navy">✓ 요청 등록됨</Badge>
        ) : pending ? (
          <span className="text-amber">Action Item 추출 중…</span>
        ) : (
          <span className="flex gap-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100">
            {choices.map((a) => (
              <button key={a.auditor_id} onClick={() => onRegister(a)} className="rounded px-1.5 py-0.5 text-navy hover:bg-navy-soft">
                감사관 {a.code} 요청 등록
              </button>
            ))}
          </span>
        )}
      </div>
      <div>
        {m.auditor_code && <b className="mr-1 font-semibold text-front">감사관 {m.auditor_code} 요청 —</b>}
        {m.text}
      </div>
    </li>
  );
}
