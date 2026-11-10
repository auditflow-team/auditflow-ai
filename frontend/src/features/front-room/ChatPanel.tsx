// Front Room 대화 창: 시간순 기록 + 메시지를 감사 요청으로 등록
import { useState, type KeyboardEvent } from "react";
import { FilePlus2, Send } from "lucide-react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";
import { Badge } from "@/shared/ui/badge";
import { cn } from "@/shared/lib/utils";
import { USE_MOCK, type MockMessage } from "@/mocks";
import { useAuditors, useCreateAuditRequest, useMessages, useSendMessage } from "./hooks";

const AUTHORS = ["Scribe", "Host"] as const;
const hhmm = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });

export function ChatPanel() {
  const { data: messages = [] } = useMessages();
  const send = useSendMessage();
  const register = useCreateAuditRequest();
  const { data: auditors = [] } = useAuditors();
  const [author, setAuthor] = useState<(typeof AUTHORS)[number]>("Scribe");
  const [picked, setPicked] = useState<string | null>(null);
  const [text, setText] = useState("");
  // 요청한 감사관 (contracts §3.1 필수). 고르지 않았으면 명단의 첫 감사관
  const auditorId = picked ?? auditors[0]?.auditor_id ?? null;
  const registerAs = (m: MockMessage) => auditorId && register.mutate({ message: m, auditor_id: auditorId });

  async function submit(asRequest: boolean) {
    const t = text.trim();
    if (!t) return;
    try {
      const m = await send.mutateAsync({ author, text: t });
      setText("");
      if (asRequest) registerAs(m);
    } catch {
      // 전송 실패 시 입력값 유지
    }
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit(false);
    }
  };

  return (
    <Card className="flex h-full min-h-0 flex-col">
      <CardHeader title="Front Room 대화" extra={<span className="text-xs text-muted">Scribe가 기록 · 요청은 감사 요청으로 등록</span>} />
      <ul className="flex-1 space-y-2 overflow-auto p-4">
        {messages.map((m) => (
          <MessageRow key={m.id} m={m} pending={register.isPending && register.variables?.message.id === m.id} onRegister={() => registerAs(m)} />
        ))}
      </ul>
      {register.error && <p className="px-4 pb-2 text-xs text-bad">{(register.error as Error).message}</p>}
      {register.data?.extraction?.status === "FAILED" && (
        <p role="status" className="px-4 pb-2 text-xs text-amber">
          요청은 등록됐지만 자동 추출에 실패했습니다. 오른쪽에서 Action Item을 직접 추가하세요.
        </p>
      )}
      <div className="space-y-2 border-t border-line p-3">
        {!USE_MOCK && (
          <p className="text-xs text-muted">감사 요청으로 등록한 내용은 서버에 저장됩니다. 등록하지 않은 메모는 이 브라우저에만 있습니다.</p>
        )}
        <div className="flex flex-wrap items-center gap-1">
          {AUTHORS.map((a) => (
            <button key={a} onClick={() => setAuthor(a)} className={cn("rounded-md px-2.5 py-1 text-xs", author === a ? "bg-navy text-white" : "bg-canvas text-muted")}>
              {a}
            </button>
          ))}
          <span className="ml-auto text-xs text-muted" id="request-auditor">요청 감사관</span>
          <div role="radiogroup" aria-labelledby="request-auditor" className="flex gap-1">
            {auditors.map((a) => (
              <button
                key={a.auditor_id}
                role="radio"
                aria-checked={auditorId === a.auditor_id}
                title={a.name}
                onClick={() => setPicked(a.auditor_id)}
                className={cn("rounded-md px-2.5 py-1 text-xs", auditorId === a.auditor_id ? "bg-front text-white" : "bg-canvas text-muted")}
              >
                감사관 {a.code}
              </button>
            ))}
          </div>
        </div>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          rows={2}
          placeholder="감사관 질문·요청을 기록하세요 (Enter 전송, Shift+Enter 줄바꿈)"
          className="w-full resize-none rounded-lg border border-line px-3 py-2 text-sm outline-none focus:border-navy"
        />
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={!text.trim() || send.isPending} onClick={() => submit(false)}>
            <Send className="size-4" /> 전송
          </Button>
          <Button size="sm" disabled={!text.trim() || send.isPending || !auditorId} onClick={() => submit(true)}>
            <FilePlus2 className="size-4" /> 전송 + 감사 요청 등록
          </Button>
        </div>
      </div>
    </Card>
  );
}

function MessageRow({ m, pending, onRegister }: { m: MockMessage; pending: boolean; onRegister: () => void }) {
  return (
    <li className={cn("group rounded-lg border p-3 text-sm", m.audit_request_id ? "border-navy/30 bg-navy-soft/30" : "border-line")}>
      <div className="mb-1 flex items-center justify-between text-xs text-muted">
        <span>{m.author} · {hhmm(m.created_at)}</span>
        {m.audit_request_id ? (
          <Badge tone="navy">감사 요청</Badge>
        ) : pending ? (
          <span className="text-amber">Action Item 추출 중…</span>
        ) : (
          <button onClick={onRegister} className="rounded px-1.5 py-0.5 text-navy opacity-0 hover:bg-navy-soft group-hover:opacity-100 focus:opacity-100">
            감사 요청으로 등록
          </button>
        )}
      </div>
      <div>{m.text}</div>
    </li>
  );
}
